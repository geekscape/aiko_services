# Usage
# ~~~~~
# pytest [-s] unit/test_record_store.py
#
# The contract of a RecordStore, and the rules of the File Implementation,
# from section 4.15, "Damage and abrupt stops", of the Recorder MVP plan.
# Each store is in a temporary directory.  No MQTT server.

import inspect
import os
import re

import pytest

from aiko_services.main import compose_instance
from aiko_services.main import record_store as record_store_module
from aiko_services.main.record_store import (
    RecordStoreFileImpl, record_store_args
)
from aiko_services.main.storage import Storage, StorageFileImpl

A = "aikotest/host/1/0/log"
B = "aikotest/host/2/0/log"

@pytest.fixture(scope="module")
def storage():
    """One Actor for all tests: its functions use the current directory, and
    two Actors with one name cannot be in one process"""

    return StorageFileImpl.create_storage(
        "test_record_store", register_service=False)

class FlushIsFast(record_store_module.Host):
    """No test here depends on the disk after the process ends"""

    def flush(self, file):
        pass

def open_file_store(storage, host=None, **arguments):
    if not os.path.lexists(".root"):
        StorageFileImpl.initialize()
    return compose_instance(RecordStoreFileImpl, {
        **record_store_args(storage), "host": host or FlushIsFast(),
        **arguments})

@pytest.fixture(params=[open_file_store], ids=["file"])
def make(request, storage, tmp_path, monkeypatch):
    """make() opens the store in this directory.  Another Implementation
    adds its own function to the parameters"""

    monkeypatch.chdir(tmp_path)
    return lambda *arguments, **keywords:  \
        request.param(storage, *arguments, **keywords)

def payloads(records):
    return [record.payload for record in records]

# --------------------------------------------------------------------------- #
# T2.2: Interface

def test_records_are_in_order_of_arrival(make):
    store = make()
    numbers = [store.add("log", A if index % 3 else B, f"text {index}")
               for index in range(100)]
    assert numbers == list(range(100))
    expected = [f"text {index}" for index in range(100)]
    assert payloads(store.list("log")) == expected    # before the flush
    assert store.flush() is True
    assert payloads(store.list("log")) == expected
    records = store.list("log")
    assert [record.number for record in records] == numbers
    assert sorted(record.at for record in records) ==  \
        [record.at for record in records]
    assert store.list("history") == []                # its own sequence
    store.close()

def test_list_with_sources_count_and_position(make):
    store = make()
    for index in range(10):
        store.add("log", A if index % 2 else B, str(index))
    store.add("log", A, None)
    store.flush()
    assert payloads(store.list("log", [A])) == ["1", "3", "5", "7", "9", None]
    assert payloads(store.list("log", [A], 2)) == ["7", "9", None]
    assert payloads(store.list("log", [B], 2)) == ["6", "8"]
    assert payloads(store.list("log", [A, B], 3)) == ["7", "8", "9", None]
    assert payloads(store.list("log", count=99))[:10] == list("0123456789")
    assert store.list("log", ["aikotest/absent/1/0/log"]) == []
    assert store.list("log", []) == []
    assert store.list("log")[-1].flag == "ended"
    positions = [record.position for record in store.list("log")]
    assert len(set(positions)) == 11 and positions == sorted(positions)
    store.add("log", A, "waits")
    assert store.list("log")[-1].position is None
    store.close()

def test_a_history_record_has_a_key(make):
    store = make()
    store.add("history", "registrar", "(add a b)", key="aikotest/host/1/1@t")
    store.flush()
    record, = store.list("history", ["registrar"])
    assert (record.source, record.key, record.payload) ==  \
        ("registrar", "aikotest/host/1/1@t", "(add a b)")
    for arguments in (("history", "registrar", "x"), ("log", A, "x", "key"),
                      ("history", "registrar", b"x", "key"),
                      ("other", A, "x"), ("../log", A, "x")):
        with pytest.raises(ValueError):
            store.add(*arguments)
    with pytest.raises(ValueError):
        store.list("other")
    store.close()

def test_update_and_redact_are_not_in_this_epic(make):
    store = make()
    with pytest.raises(NotImplementedError):
        store.update("log", [(0, "text")])
    with pytest.raises(NotImplementedError):
        store.redact("log", [0])
    store.close()

def test_storage_and_hyperspace_are_not_changed(make, tmp_path):
    """The store uses only what Storage gives today, and its records are not
    entries of Storage"""

    functions = {name for name, _ in
        inspect.getmembers(Storage, inspect.isfunction)
        if name in vars(Storage) and not name.startswith("_")}
    assert functions == {"add", "create", "destroy", "dump", "exit",
        "initialize", "link", "list", "remove", "update"}
    assert StorageFileImpl.__module__.endswith("storage_file")
    source = inspect.getsource(record_store_module)
    used = set(re.findall(r"storage\.(\w+)\(", source))
    assert used <= {"initialize", "create", "add", "list", "destroy",
                    "create_storage"}

    store = make()
    store.add("log", A, "text")
    store.close()
    assert {name for name in os.listdir(tmp_path)} ==  \
        {".root", "_hyperspace_", "log", "history"}
    assert os.path.islink("log") and os.path.islink("log/0")

# --------------------------------------------------------------------------- #

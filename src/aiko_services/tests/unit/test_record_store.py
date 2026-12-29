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

# T2.3: four properties that StoreForward needs

def test_a_payload_of_bytes(make):
    store = make()
    payload = bytes(range(256))
    store.add("log", A, payload)
    store.add("log", A, "text")
    store.flush()
    store.close()
    record, text = make().list("log")
    assert (record.payload, record.flag) == (payload, "binary")
    assert (text.payload, text.flag) == ("text", None)

def test_list_after_a_position(make):
    store = make()
    for index in range(10):
        store.add("log", A if index % 2 else B, str(index))
    store.flush()
    position = None
    seen = []
    while True:                      # as StoreForward does, 3 at a time
        records = store.list("log", count=3, after=position or (0, -1))
        if not records:
            break
        seen += payloads(records)
        position = records[-1].position
    assert seen == list("0123456789")
    fourth = store.list("log")[4].position
    assert payloads(store.list("log", [A], after=fourth)) == ["5", "7", "9"]
    assert store.list("log", after=position) == []
    store.add("log", A, "new")
    store.flush()
    store.close()
    store = make()                   # a position is correct after a start
    assert payloads(store.list("log", after=position)) == ["new"]
    store.close()

def test_a_position_is_never_used_again(make):
    seen = {}
    for start in range(5):
        store = make()
        for index in range(20):
            store.add("log", A, f"{start} {index}")
            if index % 7 == 0:
                store.flush()
        store.flush()
        for record in store.list("log"):
            if record.position is not None:
                assert seen.setdefault(record.position, record) == record
        store.close()
    assert len([r for r in seen.values() if r.payload]) == 100

class Disk(record_store_module.Host):
    """Counts what is written, and what is on the disk"""

    def __init__(self):
        self.written = b""
        self.flushed = b""

    def write(self, file, data):
        super().write(file, data)
        self.written += data

    def flush(self, file):
        self.flushed = self.written

def test_flush_before_the_reply(make):
    disk = Disk()
    store = make(disk)
    for index in range(50):
        store.add("log", A, f"record {index}")
        assert store.flush() is True
        assert f"record {index} ".encode() in disk.flushed
    store.close()

def test_the_flush_of_the_host_is_a_flush_of_the_disk(monkeypatch, tmp_path):
    """On macOS, fsync() alone leaves the data in the memory of the disk"""

    calls = []
    monkeypatch.setattr(os, "fsync", lambda file: calls.append("fsync"))
    real = record_store_module.fcntl
    monkeypatch.setattr(record_store_module.fcntl, "fcntl",
        lambda file, command: calls.append(command))
    with open(tmp_path / "file", "w") as file:
        record_store_module.Host().flush(file.fileno())
    assert calls == [getattr(real, "F_FULLFSYNC", "fsync")]

# --------------------------------------------------------------------------- #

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

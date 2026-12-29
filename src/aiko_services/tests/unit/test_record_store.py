# Usage
# ~~~~~
# pytest [-s] unit/test_record_store.py
#
# The contract of a RecordStore, and the rules of the File Implementation,
# from section 4.15, "Damage and abrupt stops", of the Recorder MVP plan.
# Each store is in a temporary directory.  No MQTT server.

import errno
import inspect
import os
import random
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

def kill(store):
    """The process ends now.  Records that wait are lost"""

    for sequence in store._sequences.values():
        if sequence._file is not None:
            os.close(sequence._file)
            sequence._file = None

def files(kind="log"):
    return sorted(int(name) for name in os.listdir(kind) if name.isdigit())

def data_of(name, kind="log"):
    with open(f"{kind}/{name}", "rb") as file:
        return file.read()

def lines_of(name, kind="log"):
    return [record_store_module.read_line(piece)
            for piece in data_of(name, kind).split(b"\n")[:-1]]

def words(name, kind="log"):
    return [line and (line.values[0] if line.word == "mark" else line.word)
            for line in lines_of(name, kind)]

JUMP = record_store_module.NUMBER_JUMP + 1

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

# T2.4: rules 1 to 5 of section 4.15, "Damage and abrupt stops"

class Faulty(FlushIsFast):
    """"fail" has the functions that give an error, and "cut" the bytes that
    a write still puts in the file"""

    def __init__(self):
        self.fail = set()
        self.cut = None
        self.error = errno.EIO
        self.time = 0.0
        self.calls = []

    def _call(self, name):
        self.calls.append(name)
        if name in self.fail:
            raise OSError(self.error, "test")

    def monotonic(self):
        self.time += 100.0           # each attempt is after the delay
        return self.time

    def write(self, file, data):
        if "write" in self.fail and self.cut:
            os.write(file, data[:self.cut])
        self._call("write")
        super().write(file, data)

    def flush(self, file):
        self._call("flush")

    def flush_paths(self, pathnames):
        self._call("flush_paths")

    def replace(self, pathname, pathname_new):
        self._call("replace")
        super().replace(pathname, pathname_new)

def test_a_new_store_has_no_abrupt_mark(make):
    store = make()
    store.close()
    store = make()
    store.add("log", A, "text")
    store.close()
    for kind in record_store_module.KINDS:
        assert b"abrupt" not in data_of(0, kind)
    assert words(0) == ["stop", "record", "stop"]
    assert [line.number for line in lines_of(0)] == [0, 1, 2]
    assert data_of("summary") == b""

def test_a_file_closes_at_its_maximum(make):
    store = make(file_size=2000)
    for index in range(100):
        store.add("log", A, f"text {index} " + "x" * (index % 50))
        if index % 9 == 0:
            store.flush()
    assert store.add("log", A, "x" * 2000) is None    # not stored at all
    store.close()
    assert len(files()) > 5
    numbers = []
    for name in files():
        data = data_of(name)
        assert 0 < len(data) <= 2000 and data.endswith(b"\n")
        numbers += [line.number for line in lines_of(name)]
    assert numbers == list(range(101))                # and the stop mark
    summary = data_of("summary").splitlines()
    assert len(summary) == len(files()) - 1
    assert summary[0].startswith(b"(file 0 %d " % len(data_of(0)))
    store = make(file_size=2000)
    assert len(store.list("log")) == 100
    store.close()

def test_the_clock_goes_back(make):
    class Clock(FlushIsFast):
        minute = 59

        def now(self):
            Clock.minute -= 1
            return f"2026-12-29T03:{Clock.minute:02d}:07.123456+00:00"

    store = make(Clock(), file_size=700)
    for index in range(20):
        store.add("log", A, str(index))
    store.close()
    store = make(Clock(), file_size=700)
    store.add("log", A, "20")
    records = store.list("log")
    assert payloads(records) == [str(index) for index in range(21)]
    times = [record.at for record in records]
    assert times == sorted(times, reverse=True)
    store.close()

@pytest.mark.parametrize("damage", [
    b"(record 12 2026", b"\x00" * 40, b"\x00" * 40 + b"\n", b"\n"])
def test_start_after_damage_uses_the_next_file(make, damage):
    store = make()
    for index in range(10):
        store.add("log", A, str(index))
    store.flush()
    kill(store)
    with open("log/0", "ab") as file:
        file.write(damage)
    before = data_of(0)
    store = make()
    store.add("log", A, "10")
    store.close()
    assert data_of(0) == before                       # rule 2
    assert words(1) == ["abrupt", "record", "stop"]
    assert lines_of(1)[0].number == 9 + JUMP
    assert payloads(make().list("log")) == [str(n) for n in range(11)]

def test_an_abrupt_stop_with_no_damage_uses_the_same_file(make):
    store = make()
    store.add("log", A, "0")
    store.flush()
    store.add("log", A, "lost")
    kill(store)
    store = make()
    store.add("log", A, "1")
    store.close()
    assert files() == [0]
    assert words(0) == ["record", "abrupt", "record", "stop"]
    number = lines_of(0)[1].number
    assert number == JUMP
    assert data_of("summary").startswith(b"(start %d " % number)

def test_a_kill_just_after_a_normal_start_is_an_abrupt_stop(make):
    """The number of a record that a client saw is not used again"""

    make().close()
    store = make()
    store.add("log", A, "on the disk")
    store.add("log", A, "seen")
    seen = store.list("log")[-1]
    assert (seen.payload, seen.position) == ("seen", None)
    kill(store)
    store = make()
    assert "abrupt" in words(0)
    assert store.add("log", A, "new") > seen.number
    store.close()

@pytest.mark.parametrize("name", ["write", "flush"])
@pytest.mark.parametrize("cut", [0, 1, 60, 200, 100_000])
def test_after_a_flush_error_the_file_changes(make, name, cut):
    host = Faulty()
    store = make(host)
    for index in range(5):
        store.add("log", A, str(index))
    assert store.flush() is True
    before = len(data_of(0))
    for index in range(5, 9):
        store.add("log", A, str(index))
    host.fail, host.cut = {name}, cut
    assert store.flush() is False
    after = data_of(0)
    assert payloads(store.list("log")) == list("012345678")
    assert [r.position is None for r in store.list("log")] ==  \
        [False] * 5 + [True] * 4
    host.fail = set()
    assert store.flush() is True
    assert data_of(0) == after                        # not used again
    if name == "write":
        assert len(after) == before + min(cut, len(after) - before)
    assert [line.number for line in lines_of(1)] == [5, 6, 7, 8]
    assert payloads(store.list("log")) == list("012345678")
    store.add("log", A, "9")
    store.close()
    assert payloads(make().list("log")) == list("0123456789")

def test_a_full_disk_does_not_make_many_files(make):
    host = Faulty()
    store = make(host)
    store.add("log", A, "0")
    store.flush()
    host.fail, host.error = {"write"}, errno.ENOSPC
    for index in range(1, 100):
        store.add("log", A, str(index))
        assert store.flush() is False
    assert len(files()) <= 2
    host.fail = set()
    assert store.flush() is True
    assert payloads(store.list("log")) == [str(n) for n in range(100)]
    store.close()

def test_the_attempts_after_an_error_have_a_delay(make):
    host = Faulty()
    store = make(host)
    store.add("log", A, "0")
    host.monotonic = lambda: host.time
    host.fail = {"flush"}
    attempts = 0
    for second in range(600):
        host.time = float(second)
        store.add("log", A, "x")
        count = len(host.calls)
        store.flush("log")
        attempts += len(host.calls) > count
    assert 8 < attempts < 20                          # and not 600
    kill(store)

def test_the_records_that_wait_have_a_bound(make):
    host = Faulty()
    store = make(host)
    store.add("log", A, "0")
    host.fail = {"flush"}
    store.flush()
    limit = record_store_module.PENDING_LINES
    skipped = record_store_module.NUMBERS_SKIPPED
    numbers = [store.add("log", A, "x") for _ in range(limit + 2 * skipped)]
    assert numbers.count(None) == 2 * skipped
    host.fail = set()
    store.flush()
    number = store.add("log", A, "after")
    assert number == limit + skipped + 1              # a reader sees a gap
    lines = record_store_module.FILE_SIZE // 56
    assert lines + limit + skipped < record_store_module.NUMBER_JUMP
    store.close()

def test_a_new_file_is_flushed_before_its_first_record(make, tmp_path):
    """The file, its link, and the seven directories above it"""

    events = []

    class Order(FlushIsFast):
        def write(self, file, data):
            events.append(("write", os.fstat(file).st_ino))
            super().write(file, data)

        def flush_paths(self, pathnames):
            events.extend(("flush", os.stat(p).st_ino) for p in pathnames)

    store = make(Order(), file_size=1000)
    for index in range(30):
        store.add("log", A, str(index))
        store.flush()
    for name in files():
        path = os.path.realpath(f"log/{name}")
        needed = [path, os.path.realpath("log"), str(tmp_path)]
        while os.path.dirname(path) != os.path.realpath(tmp_path):
            path = os.path.dirname(path)
            needed.append(path)
        assert len(needed) == 9                       # with the store itself
        first = events.index(("write", os.stat(f"log/{name}").st_ino))
        for path in needed:
            assert ("flush", os.stat(path).st_ino) in events[:first]
    store.close()

def test_a_change_of_the_current_directory_is_a_fault(make, tmp_path):
    store = make(Faulty(), file_size=500)
    store.add("log", A, "0")
    store.flush()
    (tmp_path / "other").mkdir()
    os.chdir(tmp_path / "other")
    for index in range(1, 10):
        store.add("log", A, str(index))
    assert store.flush() is False
    assert os.listdir(".") == []
    os.chdir(tmp_path)
    assert store.flush() is True
    assert payloads(store.list("log")) == list("0123456789")
    store.close()

def remove(name, kind="log", link=True):
    path = os.path.realpath(f"{kind}/{name}")
    if os.path.exists(path):
        os.remove(path)
    if link and os.path.lexists(f"{kind}/{name}"):
        os.remove(f"{kind}/{name}")

def test_no_number_is_used_again(make, tmp_path):
    """Random normal stops, kills, writes that are cut, flushed bytes that
    are lost, and a lost newest file.  "numbers" and "positions" have each
    one that a client can know.  A position is (FILE, OFFSET), so it is safe
    only while the disk keeps what it flushed.  A number is always safe"""

    source = random.Random(24)
    done = dict.fromkeys(("stop", "kill", "cut", "truncated", "lost"), 0)
    for round in range(50):
        directory = tmp_path / str(round)
        directory.mkdir()
        os.chdir(directory)
        numbers = {}
        positions = {}
        for start in range(12):
            store = make(file_size=source.choice([600, 3000]))
            for index in range(source.randint(0, 25)):
                store.add("log", A, f"{start} {index}")
                if source.random() < 0.2:
                    store.flush()
            for record in store.list("log"):
                key = (record.at, record.payload)
                assert numbers.setdefault(record.number, key) == key
                if record.position:
                    assert positions.setdefault(record.position, key) == key
            action = source.choice(list(done))
            done[action] += 1
            if action == "stop":
                store.close()
                continue
            waits = b"".join(
                data for _, data in store._sequences["log"]._pending)
            kill(store)
            newest = files()[-1]
            if action == "cut":
                with open(f"log/{newest}", "ab") as file:
                    file.write(waits[:source.randint(0, len(waits))])
            elif action == "truncated":
                size = os.path.getsize(f"log/{newest}")
                os.truncate(
                    f"log/{newest}", source.randint(min(1, size), size))
                positions = {}
            elif action == "lost":
                remove(newest, link=source.random() < 0.5)
    assert min(done.values()) > 50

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

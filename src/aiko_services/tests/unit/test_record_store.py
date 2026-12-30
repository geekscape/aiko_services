# Usage
# ~~~~~
# pytest [-s] unit/test_record_store.py
#
# The contract of a RecordStore, and the rules of the File Implementation,
# from section 4.15, "Damage and abrupt stops", of the Recorder MVP plan.
# Each store is in a temporary directory.  No MQTT server.

import errno
import functools
import inspect
import os
import random
import re
import shutil

import pytest

from aiko_services.main import compose_instance
from aiko_services.main import record_store as record_store_module
from aiko_services.main.record_store import (
    RecordStoreFileImpl, record_store_args
)
from aiko_services.main.storage import Storage, StorageFileImpl
from aiko_services.main.utilities.parser import generate_symbol

A = "aikotest/host/1/0/log"
B = "aikotest/host/2/0/log"

@functools.cache
def create_storage():
    """One Actor for the process: its functions use the current directory,
    and two Actors with one name cannot be in one process"""

    return StorageFileImpl.create_storage(
        "test_record_store", register_service=False)

@pytest.fixture
def storage():
    return create_storage()

class FlushIsFast(record_store_module.Host):
    """No test here depends on the disk after the process ends"""

    def flush(self, file):
        pass

def open_file_store(storage, host=None, **arguments):
    if not os.path.lexists(".root"):
        StorageFileImpl.initialize()
    return compose_instance(RecordStoreFileImpl, {
        **record_store_args(storage, **arguments),
        "host": host or FlushIsFast()})

@pytest.fixture(params=[open_file_store], ids=["file"])
def make(request, storage, tmp_path, monkeypatch):
    """make() opens the store in this directory.  Another Implementation
    adds its own function to the parameters"""

    monkeypatch.chdir(tmp_path)
    return lambda *arguments, **keywords:  \
        request.param(storage, *arguments, **keywords)

def payloads(records):
    """With no marks of the store: abrupt stops, and absent records"""

    return [record.payload for record in records if record.source != "*"]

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
    assert payloads(store.read("log")) == expected    # before the flush
    assert store.flush() is True
    assert payloads(store.read("log")) == expected
    records = store.read("log")
    assert [record.number for record in records] == numbers
    assert sorted(record.at for record in records) ==  \
        [record.at for record in records]
    assert store.read("history") == []                # its own sequence
    store.close()

def test_read_with_sources_count_and_position(make):
    store = make()
    for index in range(10):
        store.add("log", A if index % 2 else B, str(index))
    store.add("log", A, None)
    store.flush()
    assert payloads(store.read("log", [A])) == ["1", "3", "5", "7", "9", None]
    assert payloads(store.read("log", [A], 2)) == ["7", "9", None]
    assert payloads(store.read("log", [B], 2)) == ["6", "8"]
    assert payloads(store.read("log", [A, B], 3)) == ["7", "8", "9", None]
    assert payloads(store.read("log", count=99))[:10] == list("0123456789")
    assert store.read("log", ["aikotest/absent/1/0/log"]) == []
    assert store.read("log", []) == []
    assert store.read("log")[-1].flag == "ended"
    positions = [record.position for record in store.read("log")]
    assert len(set(positions)) == 11 and positions == sorted(positions)
    store.add("log", A, "waits")
    assert store.read("log")[-1].position is None
    store.close()

def test_a_history_record_has_a_key(make):
    store = make()
    store.add("history", "registrar", "(add a b)", key="aikotest/host/1/1@t")
    store.flush()
    record, = store.read("history", ["registrar"])
    assert (record.source, record.key, record.payload) ==  \
        ("registrar", "aikotest/host/1/1@t", "(add a b)")
    for arguments in (("history", "registrar", "x"), ("log", A, "x", "key"),
                      ("history", "registrar", b"x", "key"),
                      ("other", A, "x"), ("../log", A, "x")):
        with pytest.raises(ValueError):
            store.add(*arguments)
    with pytest.raises(ValueError):
        store.read("other")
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
    record, text = make().read("log")
    assert (record.payload, record.flag) == (payload, "binary")
    assert (text.payload, text.flag) == ("text", None)

def test_read_after_a_position(make):
    store = make()
    for index in range(10):
        store.add("log", A if index % 2 else B, str(index))
    store.flush()
    position = None
    seen = []
    while True:                      # as StoreForward does, 3 at a time
        records = store.read("log", count=3, 
            after=position or record_store_module.BEGINNING)
        if not records:
            break
        seen += payloads(records)
        position = records[-1].position
    assert seen == list("0123456789")
    fourth = store.read("log")[4].position
    assert payloads(store.read("log", [A], after=fourth)) == ["5", "7", "9"]
    assert store.read("log", after=position) == []
    store.add("log", A, "new")
    store.flush()
    store.close()
    store = make()                   # a position is correct after a start
    assert payloads(store.read("log", after=position)) == ["new"]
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
        for record in store.read("log"):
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
    assert len(store.read("log")) == 100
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
    records = store.read("log")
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
    assert payloads(make().read("log")) == [str(n) for n in range(11)]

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
    seen = store.read("log")[-1]
    assert (seen.payload, seen.position) == ("seen", None)
    kill(store)
    store = make()
    assert "abrupt" in words(0)
    assert store.add("log", A, "new") > seen.number
    store.close()

class KilledBeforeTheMark(FlushIsFast):
    """The process ends after the "start" line, and before its mark"""

    def write(self, file, data):
        if b" abrupt " in data:
            raise SystemExit
        super().write(file, data)

@pytest.mark.parametrize("kills", [1, 2])
def test_a_kill_before_the_abrupt_mark_is_not_a_lost_record(make, kills):
    store = make()
    first = store.add("log", A, "one")
    store.flush()
    kill(store)
    for _ in range(kills):
        with pytest.raises(SystemExit):
            make(host=KilledBeforeTheMark())
    store = make()
    assert words(0) == ["record", "abrupt"]
    assert lines_of(0)[-1].number == first + (kills + 1) * JUMP
    assert lines_of(0)[-1].values[1] == first
    for quick in (True, False):
        assert store.check(quick)["log"]["absent"] == 0
    assert [record.flag for record in store.read("log")] == [None, "abrupt"]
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
    assert payloads(store.read("log")) == list("012345678")
    assert [r.position is None for r in store.read("log")] ==  \
        [False] * 5 + [True] * 4
    host.fail = set()
    assert store.flush() is True
    assert data_of(0) == after                        # not used again
    if name == "write":
        assert len(after) == before + min(cut, len(after) - before)
    assert [line.number for line in lines_of(1)] == [5, 6, 7, 8]
    assert payloads(store.read("log")) == list("012345678")
    store.add("log", A, "9")
    store.close()
    assert payloads(make().read("log")) == list("0123456789")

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
    assert payloads(store.read("log")) == [str(n) for n in range(100)]
    store.close()

@pytest.mark.parametrize("count, text", [(1100, ""), (50, "x" * 1000)])
def test_a_correct_disk_refuses_no_record(make, monkeypatch, count, text):
    """More records than can wait arrive before the next flush()"""

    monkeypatch.setattr(record_store_module, "PENDING_LINES", 500)
    monkeypatch.setattr(record_store_module, "PENDING_SIZE", 20_000)
    store = make(file_size=20_000)
    for index in range(count):
        assert store.add("log", A, f"{index} {text}") == index
    report = store.check()["log"]
    assert (report["not_stored"], report["absent"]) == (0, 0)
    assert payloads(store.read("log")) ==  \
        [f"{index} {text}" for index in range(count)]
    store.close()

def test_a_read_of_records_that_wait_reads_no_file(make, monkeypatch):
    store = make()
    for index in range(20):
        store.add("log", A, str(index))
    store.flush()
    for index in range(20, 25):
        store.add("log", A, str(index))
    read = []
    pieces_at = record_store_module._Sequence._pieces_at
    monkeypatch.setattr(record_store_module._Sequence, "_pieces_at",
        lambda self, name, offsets: read.extend(offsets) or
            pieces_at(self, name, offsets))
    assert payloads(store.read("log", [A], 5)) ==  \
        ["20", "21", "22", "23", "24"]
    assert read == []
    assert payloads(store.read("log", [A], 6))[0] == "19"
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
    assert payloads(store.read("log")) == list("0123456789")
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
    one that a client can know.  A position has an offset in a file, so it is
    safe only while the disk keeps what it flushed.  A number is always
    safe"""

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
            for record in store.read("log"):
                if record.flag == "absent":
                    continue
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

# T2.5: rules 6 to 8 of section 4.15, "Damage and abrupt stops"

SIZE = 1000                          # of a file: about 10 records

def fill(make, count=60, **arguments):
    """A closed store with "count" records of three sources, in many files"""

    store = make(file_size=SIZE, **arguments)
    for index in range(count):
        source = "aikotest/host/3/0/log" if index == 20 else [A, B][index % 2]
        store.add("log", source, f"text {index}")
    assert store.close() is True
    assert len(files()) > 4

def damage(name, number):
    """Change one byte of the text of a record"""

    data = bytearray(data_of(name))
    line, = [record_store_module.record_line(
        line.number, line.at, *line.values) for line in lines_of(name)
        if line and line.number == number and line.word == "record"]
    data[data.index(line) + len(line) - 12] ^= 1
    with open(f"log/{name}", "r+b") as file:
        file.write(data)

def snapshot():
    """Each byte and each time, of all files, links and directories"""

    result = {}
    for directory, names, file_names in os.walk("."):
        for name in [*names, *file_names]:
            path = os.path.join(directory, name)
            status = os.lstat(path)
            data = None
            if os.path.isfile(path) and not os.path.islink(path):
                with open(path, "rb") as file:
                    data = file.read()
            result[path] = (status.st_mtime_ns, status.st_ino, data)
    return result

def marks(records, flag="absent"):
    return [(record.number, record.payload) for record in records
            if record.flag == flag]

def test_a_read_continues_after_damage(make):
    fill(make)
    damage(1, lines_of(1)[2].number)
    damage(1, lines_of(1)[4].number)
    damage(1, lines_of(1)[5].number)
    remove(3)
    first = lines_of(2)[-1].number + 1
    count = lines_of(4)[0].number - first
    begin = lines_of(1)[0].number
    lost = {begin + 2, begin + 4, begin + 5, *range(first, first + count)}
    store = make(file_size=SIZE)
    expected = [(begin + 2, 1), (begin + 4, 2), (first, count)]
    for sources in (None, [A], [B, A]):
        records = store.read("log", sources)
        assert marks(records) == expected
        numbers = [record.number for record in records]
        assert numbers == sorted(numbers)
    assert payloads(store.read("log")) ==  \
        [f"text {n}" for n in range(60) if n not in lost]
    record, = [r for r in store.read("log") if r.number == first]
    assert record.at == lines_of(4)[0].at             # of the record after it
    assert marks(store.read("log", count=3)) == []
    report = store.check()["log"]
    assert (report["damaged"], report["absent"]) == (3, 3 + count)
    assert {name for name, _ in report["problems"]} >= {"1", "3"}
    store.close()

def test_the_first_and_the_oldest_records_are_absent(make):
    fill(make)
    count = lines_of(1)[0].number
    remove(0)
    store = make(file_size=SIZE)
    assert marks(store.read("log")) == [(0, count)]
    assert marks(store.read("log", count=2)) == []
    store.close()

def test_records_in_damaged_lines_after_a_position_are_absent(make):
    fill(make)
    position = [record.position for record in make().read("log")][11]
    number = 12
    name = position[0] if number in [
        line.number for line in lines_of(position[0])] else position[0] + 1
    damage(name, number)
    store = make(file_size=SIZE)
    records = store.read("log", after=position)
    assert marks(records) == [(12, 1)]
    assert payloads(records)[0] == "text 13"
    store.close()

@pytest.mark.parametrize("sources", [None, [A, B]])
@pytest.mark.parametrize("link", [True, False])
def test_the_file_of_a_position_is_lost(make, link, sources):
    """The number in the position shows how many records are absent"""

    fill(make)
    record = [r for r in make().read("log")
              if r.position[0] == 1][2]
    assert record.position[2] == record.number
    last = lines_of(1)[-1].number
    remove(1, link=link)
    for read_only in (True, False):
        store = make(file_size=SIZE, read_only=read_only)
        for count in (5, None):
            records = store.read("log", sources, count, record.position)
            assert marks(records) == [
                (record.number + 1, last - record.number)]
            assert payloads(records)[0] == f"text {last + 1}"
        store.close()

@pytest.mark.parametrize("name", ["1.index", "summary", "changes"])
@pytest.mark.parametrize("action", ["file", "link", "cut", "byte", "empty"])
def test_a_removed_index_is_made_again(make, name, action):
    fill(make)
    before = {name: data_of(name) for name in ("1.index", "summary")}
    records = make(file_size=SIZE).read("log")
    data = data_of(name)
    if action in ("file", "link"):
        remove(name, link=action == "link")
    else:
        new = {"cut": data[:-5], "empty": b"",
               "byte": data[:20] + b"?" + data[21:]}[action]
        with open(f"log/{name}", "wb") as file:
            file.write(new)
    store = make(file_size=SIZE)
    assert store.read("log", [B], 30) ==  \
        [r for r in records if r.source == B]
    assert store.read("log") == records
    store.flush()
    assert os.path.islink(f"log/{name}")              # an entry of Storage
    if name != "changes":
        assert data_of(name) == before[name]
    assert store.check()["log"]["problems"] == []
    store.close()

def test_an_index_that_omits_a_record_is_not_used(make):
    """The index has a correct checksum and agrees with itself"""

    fill(make)
    expected = make(file_size=SIZE).read("log", [B])
    contents = record_store_module._read_index(
        data_of("2.index").splitlines(keepends=True))
    contents.offsets[B].pop(1)
    contents.sources[B][0] -= 1
    contents.lines -= 1
    with open("log/2.index", "wb") as file:
        file.write(record_store_module._index_lines(contents))
    store = make(file_size=SIZE)
    assert ("2.index", "absent, or not correct") in  \
        store.check()["log"]["problems"]
    assert store.read("log", [B]) == expected
    assert store.check()["log"]["problems"] == []     # it is made again
    store.close()

def test_an_index_with_a_wrong_place_is_not_used(make):
    fill(make)
    expected = make(file_size=SIZE).read("log", [B])
    contents = record_store_module._read_index(
        data_of("2.index").splitlines(keepends=True))
    for wrong in (contents.offsets[A][0], contents.offsets[B][1] + 1):
        changed = record_store_module._read_index(
            data_of("2.index").splitlines(keepends=True))
        changed.offsets[B][1] = wrong
        with open("log/2.index", "wb") as file:
            file.write(record_store_module._index_lines(changed))
        assert make(file_size=SIZE).read("log", [B]) == expected

def simple_list(sources, count):
    """A complete read with no index: the rules of section 4 of the record
    form, as simple as possible.  The summary gives only the numbers of the
    abrupt starts, because the file with a mark can be lost"""

    starts = []                      # (the number before it, its number)
    for line in data_of("summary").splitlines():
        if line.startswith(b"(start "):
            _, number, _, previous, _ = line.split()
            starts.append((-1 if previous == b"none" else int(previous),
                int(number)))
    starts.sort()
    lines = {}
    for name in files():
        offset = 0
        for piece in data_of(name).splitlines(keepends=True):
            line = record_store_module.read_line(piece.rstrip(b"\n"))
            if line and piece.endswith(b"\n"):
                lines.setdefault(
                    line.number, (line, (name, offset, line.number)))
            offset += len(piece)
    result = []
    expected = 0
    for number, (line, position) in sorted(lines.items()):
        abrupt = line.word == "mark" and line.values[0] == "abrupt"
        for previous, start in [*starts, (number - 1, number)]:
            if expected <= start <= number:
                last = min(previous, number - 1)
                if last >= expected:
                    result.append((expected, line.at, "*",
                        last - expected + 1, "absent", None))
                expected = max(expected, start)
        expected = number + 1
        if abrupt:
            result.append((number, line.at, "*", None, "abrupt", position))
        elif line.word == "record" and (
            sources is None or line.values[0] in sources):
            result.append(
                (number, line.at, *line.values, None, position))
    usual = [r for r in result if r[4] is None]
    if count is None or len(usual) < count:
        return result
    return [r for r in result if r[0] >= usual[-count][0]]

def test_the_index_gives_the_same_as_a_complete_read(make, tmp_path):
    """Random stores with abrupt stops, damage and lost files.

    If a line of another source is damaged after the index was made, the
    index shows that no record of these sources is lost.  A complete read
    cannot know that, and gives an "absent" mark.  So the marks are the same
    only if the index is as new as the damage"""

    source = random.Random(25)
    names = [f"aikotest/host/{n}/0/log" for n in range(6)]
    absent = abrupt = 0
    for round in range(25):
        directory = tmp_path / str(round)
        directory.mkdir()
        os.chdir(directory)
        for start in range(source.randint(1, 5)):
            store = make(file_size=SIZE)
            for index in range(source.randint(0, 40)):
                name = names[min(int(source.expovariate(0.8)), 5)]
                store.add("log", name, f"{start} {index}")
            store.flush()
            store.close() if source.random() < 0.4 else kill(store)
        for _ in range(source.choice([0, 0, 1, 2])):
            name = source.choice(files()[:-1] or [0])
            numbers = [line.number for line in lines_of(name)
                       if line and line.word == "record"]
            if source.random() < 0.3 and name:
                remove(name)
            elif numbers:
                damage(name, source.choice(numbers))
        is_new = source.random() < 0.5
        if is_new:
            for name in ["summary", *(f"{name}.index" for name in files())]:
                remove(name)
        store = make(file_size=SIZE)
        reader = make(file_size=SIZE, read_only=True)
        for _ in range(12):
            sources = source.choice(
                [None, names[:1], names[4:], names[1:4], ["no/such/0/log"]])
            count = source.choice([None, 1, 3, 20, 1000])
            expected = simple_list(sources, count)
            for used in (store, reader):
                records = used.read("log", sources, count)
                found = [(r.number, r.at, r.source, r.payload, r.flag,
                    r.position) for r in records]
                if is_new or sources is None:
                    assert found == expected
                assert [r for r in found if r[4] != "absent"] ==  \
                    [r for r in expected if r[4] != "absent"]
            absent += len(marks(records))
            abrupt += len(marks(records, "abrupt"))
        store.close()
    assert absent > 50 and abrupt > 100

def test_an_abrupt_stop_has_a_mark(make):
    fill(make)
    store = make(file_size=SIZE)
    store.add("log", A, "before")
    kill(store)
    store = make(file_size=SIZE)
    store.add("log", A, "after")
    records = store.read("log", [B], None)
    assert records[-1].flag == "abrupt" and records[-1].source == "*"
    assert marks(records) == []                       # nothing is absent
    report = store.check()["log"]
    assert report["abrupt"] == [(records[-1].number, records[-1].at)]
    assert report["absent"] == 0
    store.close()

@pytest.mark.parametrize("sources", [None, [A]])
def test_a_store_with_a_different_jump_is_read(make, monkeypatch, sources):
    """A mark has the number before the jump.  So a later version can change
    the jump, and still read a store that an earlier one wrote"""

    expected = []
    for start, jump in enumerate((500, 200_000, 7_000, 1_000_000)):
        with monkeypatch.context() as patch:
            patch.setattr(record_store_module, "NUMBER_JUMP", jump)
            store = make(file_size=SIZE)
        for index in range(25):
            store.add("log", A, f"{start} {index}")
            expected.append(f"{start} {index}")
        store.flush()
        kill(store)
    remove("summary")                                 # it is made again
    remove(f"{files()[2]}.index")
    for read_only in (True, False):
        store = make(file_size=SIZE, read_only=read_only)
        records = store.read("log", sources)
        assert payloads(records) == expected
        assert marks(records) == []
        report = store.check()["log"]
        assert (report["absent"], report["damaged"]) == (0, 0)
        store.close()
    assert store.check()["log"]["problems"] == []
    lost = lines_of(1)[2].number                      # an absent one is seen
    damage(1, lost)
    store = make(file_size=SIZE)
    assert marks(store.read("log", sources)) == [(lost, 1)]
    store.close()

def change(number, target=3, mark=None):
    at = "2026-12-29T03:15:08.123456+00:00"
    if mark:
        return record_store_module.mark_line(number, at, "redact", target,
            [(0, 0, 100)])
    return record_store_module.update_line(number, at, target, "new")

def test_a_change_that_is_only_in_changes_stays(make):
    """Also when "changes" is made again, because it is damaged"""

    fill(make)
    number = lines_of(files()[-1])[-1].number
    line = change(number + 500)
    with open("log/changes", "wb") as file:
        file.write(b"(update damaged\n" + line)
    store = make(file_size=SIZE)
    assert data_of("changes") == line
    assert store.add("log", A, "new") == number + 500 + JUMP + 1
    store.close()

def test_the_start_adds_a_change_that_changes_does_not_have(make):
    fill(make)
    newest = files()[-1]
    number = lines_of(newest)[-1].number
    lines = [change(number + 1), change(number + 2, mark="redact")]
    with open(f"log/{newest}", "ab") as file:
        file.write(b"".join(lines))
    store = make(file_size=SIZE)
    assert data_of("changes") == b"".join(lines)
    store.close()
    remove("changes")                                 # and from older files
    make(file_size=SIZE).close()
    store = make(file_size=SIZE)
    for index in range(40):
        store.add("log", A, "x")
    store.close()
    remove("changes")
    make(file_size=SIZE).close()
    assert data_of("changes") == b"".join(lines)

@pytest.mark.parametrize("cut", [0, 1])
def test_changes_that_lost_complete_lines_is_made_again(make, cut):
    """Each line that is left is correct"""

    store = make(file_size=SIZE)
    for index in range(3):
        store.add("log", A, f"text {index}")
    store.flush()
    kill(store)
    lines = [change(3, 1), change(4, 2, mark="redact")]
    with open("log/0", "ab") as file:
        file.write(b"".join(lines))
    store = make(file_size=SIZE)
    for index in range(40):
        store.add("log", A, "x")
    store.close()
    with open("log/changes", "wb") as file:
        file.write(b"".join(lines[:cut]))
    for read_only in (True, False):
        store = make(file_size=SIZE, read_only=read_only)
        assert value_of(store, 1) == ("new", "updated")
        assert value_of(store, 2) == (None, "redacted")
        store.close()
    assert data_of("changes") == b"".join(lines)

def test_the_only_file_becomes_empty(make):
    """Its numbers and positions are not used again"""

    store = make()
    for index in range(3):
        store.add("history", A, "value", "key")
    store.close()
    os.truncate("history/0", 0)
    store = make()
    assert store.add("history", A, "new", "key") > 200_000
    store.flush()
    assert lines_of(0, "history")[0].values == ["abrupt", -1]
    assert b" abrupt none " in data_of(0, "history")
    assert marks(store.read("history")) == []
    assert store.check()["history"]["abrupt"]
    store.close()

def test_a_damaged_line_before_a_stop_mark(make):
    """Rule 4: no new record goes after damaged bytes"""

    store = make()
    for index in range(5):
        store.add("log", A, f"text {index}")
    store.close()
    damage(0, 2)
    before = data_of(0)
    store = make()
    assert store.add("log", A, "new") == 6            # the stop was normal
    store.close()
    assert data_of(0) == before and files() == [0, 1]
    assert marks(make().read("log")) == [(2, 1)]

def test_a_line_that_is_not_a_list_does_not_stop_the_store(make):
    """The checksum is correct"""

    fill(make)
    close_line = record_store_module._close_line
    with open(f"log/{files()[-1]}", "ab") as file:
        for text in ("hello", "((x) 1 AT a", "()", "(", ""):
            file.write(close_line(text))
    with open("log/1.index", "ab") as file:
        file.write(close_line("(other (1) (2)"))
    store = make(file_size=SIZE)
    assert len(payloads(store.read("log", [A, B]))) == 59
    store.close()

def test_a_large_file_number_and_a_large_file_size(make):
    fill(make)
    newest = files()[-1]
    with open("log/3000000", "w"):
        pass
    store = make(file_size=SIZE)
    assert (f"{newest + 1} to 2999999", "absent, or it was never made") in  \
        store.check()["log"]["problems"]
    store.close()
    with pytest.raises(ValueError):
        make(file_size=record_store_module.FILE_SIZE + 1)

def test_check_changes_nothing(make):
    """Each byte and each time stays, also when there are problems"""

    fill(make)
    damage(1, lines_of(1)[2].number)
    remove(3)
    remove("2.index")
    for name, data in (("summary", data_of("summary")[:-9]), (0, None)):
        if data is not None:
            with open(f"log/{name}", "wb") as file:
                file.write(data)
    before = snapshot()
    reader = make(file_size=SIZE, read_only=True)
    for quick in (True, False):
        report = reader.check(quick)["log"]
        assert set(report["sources"]) ==  \
            {A, B, "aikotest/host/3/0/log"}
    reader.read("log", [A])
    reader.read("log", after=record_store_module.BEGINNING)
    assert reader.flush() is True
    assert reader.close() is True
    assert snapshot() == before
    names = {name for name, _ in report["problems"]}
    assert names == {"1", "1.index", "3", "2.index", "summary"}
    with pytest.raises(ValueError):
        reader.add("log", A, "text")
    store = make(file_size=SIZE)                      # the owner of the store
    store.add("log", A, "text")
    store.flush()
    before = snapshot()
    store.check()
    store.check(quick=True)
    assert snapshot() == before
    store.close()

def test_the_report_of_check(make):
    class Clock(FlushIsFast):
        times = iter([5, 6, 4, 7] + [8] * 9)

        def now(self):
            return f"2026-12-29T03:15:{next(Clock.times):02d}.000000+00:00"

    make(Clock()).close()
    store = make(Clock())
    for text in "abc":
        store.add("log", A if text != "b" else B, text)
    store.flush()
    report = store.check()["log"]
    assert (report["files"], report["lines"]) == (1, 4)
    assert report["size"] == len(data_of(0))
    assert report["sources"][A][0] == 2 and report["sources"][B][0] == 1
    assert len(report["clock"]) == 1
    assert (report["state"], report["error"]) == ("storing", None)
    assert report["problems"] == []
    store.close()
    host = Faulty()
    store = make(host)
    store.add("log", A, "0")
    host.fail = {"write"}
    store.add("log", A, "1")
    store.flush()
    report = store.check(quick=True)["log"]
    assert (report["state"], report["pending"]) == ("fault", 1)
    assert "test" in report["error"]
    kill(store)

def test_a_reader_follows_a_store_that_is_in_use(make):
    store = make(file_size=SIZE)
    reader = make(file_size=SIZE, read_only=True)
    position = record_store_module.BEGINNING
    seen = []
    for index in range(100):
        store.add("log", A, str(index))
        if index % 7 == 0:
            store.flush()
        records = reader.read("log", after=position)
        seen += payloads(records)
        if records:
            position = records[-1].position
    store.close()
    seen += payloads(reader.read("log", after=position))
    assert seen == [str(index) for index in range(100)]

def test_a_store_that_was_copied_is_refused_until_root_is_changed(
    make, tmp_path):

    store_path, copy = tmp_path / "store", tmp_path / "copy"
    store_path.mkdir()
    os.chdir(store_path)
    fill(make)
    shutil.copytree(store_path, copy, symlinks=True)
    os.chdir(copy)
    before = snapshot()
    for read_only in (True, False):
        with pytest.raises(ValueError, match="ln -sfn"):
            make(read_only=read_only)
    assert snapshot() == before
    os.remove(".root")
    os.symlink(copy, ".root")
    store = make(file_size=SIZE)
    store.add("log", A, "in the copy")
    assert len(payloads(store.read("log"))) == 61
    store.close()
    os.chdir(store_path)
    assert len(payloads(make(file_size=SIZE).read("log"))) == 60

# T2.6: names from the bus

def all_paths():
    return sorted(os.path.join(directory, name)
        for directory, names, file_names in os.walk(".")
        for name in [*names, *file_names])

def test_no_name_makes_a_file(make, tmp_path):
    """Sources and keys are data in a line"""

    store = make()
    store.add("log", A, "text")
    store.add("history", A, "value", "key")
    store.flush()
    before = all_paths()
    outside = sorted(os.listdir(tmp_path.parent))
    correct = ["..", "../../x", "/etc/x", "A", "a", "summary", "0", ".root",
        "x/0/log", "a b", "(a b)", "a:b", "3:abc", "'q'", "é" * 256,
        "\u2028", "*", "%s"]
    for name in correct:
        assert store.add("log", name, f"text {name}") is not None
        assert store.add("log", name, None) is not None
        assert store.add("history", name, f"value {name}", name) is not None
    wrong = ["", "a" * 257, "a:", ":", "a\nb", "a\0b", "a\x7f", "a\x85b",
        "\ud800", None, 7, b"a"]
    for name in wrong:
        with pytest.raises(ValueError):
            store.add("log", name, "text")
        with pytest.raises(ValueError):
            store.add("history", name, "value", "key")
        if name is not None:
            with pytest.raises(ValueError):
                store.add("history", A, "value", name)
    with pytest.raises(ValueError):
        store.add("log", A, "\ud800")
    store.close()
    assert all_paths() == before
    assert sorted(os.listdir(tmp_path.parent)) == outside
    store = make()
    for name in correct:
        record, mark = store.read("log", [name])
        assert (record.source, record.payload) == (name, f"text {name}")
        assert (mark.source, mark.flag) == (name, "ended")
        record, = store.read("history", [name])
        assert (record.key, record.payload) == (name, f"value {name}")
    assert store.check()["log"]["problems"] == []
    store.close()

# T2.8: lines that Epic E6 writes.  Here, the test writes them

NOW = "2026-12-29T03:15:08.123456+00:00"

def redact_line(line):
    """The new bytes of a record, from section 5.3 of the record form"""

    text = line.values[-1].replace("\\", "\\\\").replace("\n", "\\n")
    size = len(text.encode()) - len(text)
    space = "  " if len(line.values) == 3 else " "
    names = " ".join(map(generate_symbol, line.values[:-1]))
    data = f"{len(text)}:{'*' * len(text)}{' ' * size}" if text else '""'
    return record_store_module._close_line(
        f"(redact{space}{line.number} {line.at} {names} {data}")

def write_lines(make, kind="log", form=lambda number: []):
    """A store with ten records, then the lines, and one more record"""

    store = make()
    for index in range(10):
        key = f"key {index}" if kind == "history" else None
        assert store.add(kind, A, f"é {index}\n", key) == index
    store.flush()
    kill(store)
    lines = form(10)
    with open(f"{kind}/0", "ab") as file:
        file.write(b"".join(lines))
        file.write(record_store_module.mark_line(
            10 + len(lines), NOW, "stop"))
    return make()

def redact_mark(number, target):
    return record_store_module.mark_line(
        number, NOW, "redact", target, [(0, 0, 100)])

def value_of(store, number, kind="log", **arguments):
    record, = [record for record in store.read(kind, **arguments)
               if record.number == number]
    return record.payload, record.flag

@pytest.mark.parametrize("kind", ["log", "history"])
def test_an_update_line_is_applied(make, kind):
    update_line = record_store_module.update_line
    store = write_lines(make, kind, lambda number: [
        update_line(number, NOW, 3, "first"),
        update_line(number + 1, NOW, 3, "second é\n"),
        update_line(number + 2, NOW, 4, "")])
    for arguments in ({}, {"sources": [A]}, {"count": 8}):
        assert value_of(store, 3, kind, **arguments) ==  \
            ("second é\n", "updated")
        assert value_of(store, 4, kind, **arguments) == ("", "updated")
        assert value_of(store, 5, kind, **arguments) == ("é 5\n", None)
    records = store.read(kind)
    assert [record.number for record in records] == list(range(10))
    before = lines_of(0, kind)[3]
    assert (records[3].at, records[3].source, records[3].position[0]) ==  \
        (before.at, A, 0)
    assert records[3].key == ("key 3" if kind == "history" else None)
    assert marks(records) == []
    store.close()
    remove(0, kind)                                   # only in "changes"
    store = make()
    store.add(kind, A, "after", "key" if kind == "history" else None)
    store.flush()
    assert data_of("changes", kind).count(b"(update ") == 3
    store.close()

@pytest.mark.parametrize("kind", ["log", "history"])
def test_a_redact_line_hides_the_record(make, kind):
    """The mark alone, the new line alone, and both"""

    store = write_lines(make, kind, lambda number: [
        redact_mark(number, 3), redact_mark(number + 1, 4)])
    store.close()
    data = data_of(0, kind)
    for index in (4, 5):
        line = lines_of(0, kind)[index]
        old = data.split(b"\n")[index] + b"\n"
        new = redact_line(line)
        assert len(new) == len(old)
        data = data.replace(old, new)
    with open(f"{kind}/0", "r+b") as file:
        file.write(data)
    for read_only in (True, False):
        store = make(read_only=read_only)
        for arguments in ({}, {"sources": [A]}, {"count": 8}):
            for number in (3, 4, 5):
                assert value_of(store, number, kind, **arguments) ==  \
                    (None, "redacted")
        records = store.read(kind)
        assert [r.number for r in records] == list(range(10))
        assert {r.source for r in records} == {A}
        assert records[4].key == ("key 4" if kind == "history" else None)
        assert store.check()[kind]["problems"] == []
        store.close()

def test_a_redacted_copy_hides_the_other_copy(make):
    """After a write error, a record can be in two files"""

    store = make(file_size=SIZE)
    for index in range(12):
        store.add("log", A, f"text {index}")
    store.close()
    names = files()
    first = lines_of(0)[-1]
    with open(f"log/{names[-1]}", "ab") as file:
        file.write(redact_line(first))
    remove("summary")
    store = make(file_size=SIZE)
    for arguments in ({}, {"sources": [A]}, {"count": 12}):
        assert value_of(store, first.number, **arguments) ==  \
            (None, "redacted")
    store.close()

def test_a_redact_is_final(make):
    update_line = record_store_module.update_line
    store = write_lines(make, "log", lambda number: [
        update_line(number, NOW, 3, "before"), redact_mark(number + 1, 3),
        update_line(number + 2, NOW, 3, "after")])
    assert value_of(store, 3) == (None, "redacted")
    store.close()
    with open("log/changes", "rb") as file:
        assert file.read().count(b"\n") == 3
    remove("changes")
    assert value_of(make(), 3) == (None, "redacted")

def test_an_unknown_word_is_ignored_and_counted(make):
    close_line = record_store_module._close_line
    store = write_lines(make, "log", lambda number: [
        close_line(f"(future {number} {NOW} {A} 4:text"),
        close_line(f"(mark {number + 1} {NOW} future x")])
    assert payloads(store.read("log")) ==  \
        [f"é {index}\n" for index in range(10)]
    assert marks(store.read("log")) == []
    assert files() == [0]                             # this is no damage
    report = store.check()["log"]
    assert report["unknown"] == 2
    assert (report["damaged"], report["absent"]) == (0, 0)
    store.close()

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

# --------------------------------------------------------------------------- #
# T3.3: the newest records of the newest sources, and the lock

def newest(store, sources=9, count=9, files=9, select=lambda source: True):
    return [(source, payloads(records)) for source, records in
            store.newest("log", select, sources, count, files)]

def test_the_newest_records_of_the_newest_sources(make):
    store = make(file_size=400)
    for index in range(12):
        store.add("log", A if index % 3 else B, f"text {index}")
        store.flush()
    store.add("log", A, None)                        # a mark is not counted
    store.add("log", A, b"\xff\x00")
    store.flush()
    assert len(files()) > 2
    a = [f"text {index}" for index in (1, 2, 4, 5, 7, 8, 10, 11)]
    b = [f"text {index}" for index in (0, 3, 6, 9)]

    assert newest(store) == [(B, b), (A, [*a, b"\xff\x00"])]
    assert newest(store, count=2) == [(B, b[-2:]), (A, [a[-1], b"\xff\x00"])]
    assert newest(store, sources=1, count=2) == [(A, [a[-1], b"\xff\x00"])]
    assert newest(store, select=lambda source: source == B) == [(B, b)]
    store.close()

    os.remove("log/0.index")                         # it is made again
    store = make(file_size=400)
    assert newest(store) == [(B, b), (A, [*a, b"\xff\x00"])]
    store.close()

def test_newest_has_a_bound_on_files(make, monkeypatch):
    store = make(file_size=300)
    store.add("log", B, "old")
    for index in range(40):
        store.add("log", A, f"text {index}")
    store.close()
    assert len(files()) > 12
    store = make(file_size=300)
    opened = set()
    pieces_at = record_store_module._Sequence._pieces_at
    monkeypatch.setattr(record_store_module._Sequence, "_pieces_at",
        lambda self, name, offsets:
            opened.add(name) or pieces_at(self, name, offsets))

    (source, texts), = newest(store, files=3, count=99)

    assert source == A and texts[-1] == "text 39" and "text 0" not in texts
    assert opened == set(files()[-3:])
    store.close()

def test_newest_after_a_write_error_has_each_record_one_time(make):
    """The records of the error are in two files, with the same numbers"""

    host = Faulty()
    store = make(host=host)
    store.add("log", A, "first")
    host.fail.add("flush")
    store.add("log", A, "second")
    assert store.flush() is False
    host.fail.clear()
    assert store.flush() is True
    assert [words(name).count("record") for name in files()] == [2, 1]

    assert newest(store) == [(A, ["first", "second"])]
    store.close()

def test_the_lock_is_for_one_process(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(record_store_module, "LOCK_TIMEOUT", 0.1)
    lock = record_store_module.lock_store()
    assert open("lock").read() == "(store 1 56ee3ed5)\n"
    assert os.stat("lock").st_mode & 0o777 == 0o600
    assert record_store_module.is_store_locked()

    with pytest.raises(ValueError, match="in use"):
        record_store_module.lock_store()

    os.close(lock)
    assert not record_store_module.is_store_locked()
    os.close(record_store_module.lock_store())
    assert open("lock").read() == "(store 1 56ee3ed5)\n"

@pytest.mark.parametrize("data, is_correct", [
    (record_store_module._close_line("(store 2"), False),
    (record_store_module._close_line("(store 1"), True),
    (b"", True), (b"(store 9 damaged", True)])
def test_the_version_of_the_store(tmp_path, monkeypatch, data, is_correct):
    """A later version is refused.  An abrupt stop can leave part of a line"""

    monkeypatch.chdir(tmp_path)
    with open("lock", "wb") as file:
        file.write(data)
    if is_correct:
        os.close(record_store_module.lock_store())
        assert open("lock").read() == "(store 1 56ee3ed5)\n"
    else:
        with pytest.raises(ValueError, match="version 2"):
            record_store_module.lock_store()
        assert open("lock", "rb").read() == data
        assert not record_store_module.is_store_locked()

# Usage
# ~~~~~
# pytest [-s] unit/test_record_store_damage.py
#
# The three promises of section 4.15, "Damage and abrupt stops", of the
# Recorder MVP plan, after each type of damage:
#
# 1. A confirmed record is not lost, unless the damage is in its bytes
# 2. A wrong record is not returned
# 3. Damage stays small, and the store starts and continues
#
# A test can pass because the damage did not occur, so each one counts it.
# The seeds are fixed.  "-s" shows the counts.

import errno
import os
import random
import shutil

from aiko_services.main import record_store as record_store_module
from aiko_services.tests.unit import test_record_store as support

A, B = support.A, support.B
storage = support.storage                                          # fixtures
make = support.make

SIZE = 1000                          # of a file: about 10 records

def expect(store, confirmed, possible, lost_maximum=0):
    """Promises 1 and 2.  Each lost record is reported as absent, or an
    abrupt mark goes over it, or it is newer than the last correct line.
    Gives how many confirmed records are lost"""

    listed = store.read("log")
    records = [r for r in listed if r.source != "*"]
    found = {record.number: record.payload for record in records}
    assert len(found) == len(records)                 # each one time
    for number, payload in found.items():
        assert possible[number] == payload            # no wrong record
    lost = set(confirmed) - set(found)
    assert len(lost) <= lost_maximum
    absent = [range(number, number + count)
              for number, count in support.marks(listed)]
    assert not any(number in numbers for number in found for numbers in absent)
    absent += [range(number - support.JUMP + 1, number)
               for number, _ in support.marks(listed, "abrupt")]
    newest = max(found, default=-1)
    for number in lost:
        assert number > newest or any(number in numbers for numbers in absent)
    return len(lost)

def expect_continue(make, confirmed, possible, lost_maximum=0, **arguments):
    """Promise 3: a start, a new record, and one more start"""

    store = make(file_size=SIZE, **arguments)
    lost = expect(store, confirmed, possible, lost_maximum)
    number = store.add("log", B, "new")
    assert number > max(possible, default=-1)
    assert store.flush() is True
    store.close()
    possible = {**possible, number: "new"}
    confirmed = {**confirmed, number: "new"}
    reader = make(file_size=SIZE, read_only=True)
    assert expect(reader, confirmed, possible, lost_maximum) == lost
    assert reader.read("log")[-1].payload == "new"
    return lost

def make_store(make, count=60, close=True):
    """The current directory gets a store, and "confirmed" is its records"""

    store = make(file_size=SIZE)
    confirmed = {}
    for index in range(count):
        text = f"text {index} " + "é\n'"[:index % 4]
        confirmed[store.add("log", [A, B][index % 2], text)] = text
        if index % 5 == 0:
            store.flush()
    assert store.flush() is True
    store.close() if close else support.kill(store)
    return confirmed

def copy_store(tmp_path, name):
    """Make a copy of the store "base" the current directory"""

    path = tmp_path / str(name)
    shutil.copytree(tmp_path / "base", path, symlinks=True)
    os.chdir(path)
    os.remove(".root")
    os.symlink(path, ".root")

def enter_base(tmp_path):
    (tmp_path / "base").mkdir()
    os.chdir(tmp_path / "base")

# --------------------------------------------------------------------------- #

def test_the_last_write_is_cut_at_each_byte(make, tmp_path):
    enter_base(tmp_path)
    confirmed = make_store(make, 5, close=False)
    possible = dict(confirmed)
    data = b""
    for index in range(5, 8):
        text = f"é {index}\n"
        data += record_store_module.record_line(
            index, "2026-12-29T03:15:07.123456+00:00", A, text)
        possible[index] = text
    damaged = 0
    for cut in range(len(data) + 1):
        copy_store(tmp_path, cut)
        with open("log/0", "ab") as file:
            file.write(data[:cut])
        before = support.data_of(0)
        complete = dict(list(possible.items())[:5 + data[:cut].count(b"\n")])
        is_damaged = data[:cut][-1:] not in (b"", b"\n")
        damaged += is_damaged
        assert expect_continue(make, complete, possible) == 0
        assert support.data_of(0).startswith(before)
        assert len(support.files()) == 1 + is_damaged
    assert damaged == len(data) - 3
    print(f"cuts: {len(data) + 1}, incomplete lines: {damaged}")

def test_a_category_that_is_not_complete_is_made_again(make, tmp_path):
    """After a power failure in the first start of a store"""

    for index in range(4):
        path = tmp_path / str(index)
        path.mkdir()
        os.chdir(path)
        support.StorageFileImpl.initialize()
        if index % 2:
            make(file_size=SIZE).close()
            for name in support.files():
                support.remove(name)
            for name in ("summary", "changes"):
                support.remove(name, link=index == 1)
            os.remove("log/.root")
        else:
            os.symlink(".root/_hyperspace_/aa/bb/cc/dd/ee/ff", "log")
            if index:
                os.makedirs(os.path.realpath("log"))
        confirmed = make_store(make)
        assert expect_continue(make, confirmed, confirmed) == 0
        os.remove("log/.root")                        # and all files stay
        assert expect_continue(make, confirmed, {
            **confirmed, max(confirmed) + 2: "new"}) == 0

def test_a_damaged_list_of_storage_does_not_stop_the_store(make, tmp_path):
    enter_base(tmp_path)
    confirmed = make_store(make)
    path = record_store_module.STORAGE_PATHS
    for damage in (b"\xa4\xff", bytes(100)):
        with open(path, "ab") as file:
            file.write(damage)
        store = make(file_size=SIZE)
        for index in range(20):
            text = f"after {index}"
            confirmed[store.add("log", A, text)] = text
        assert store.flush() is True
        store.close()
    assert os.path.exists(f"{path}.damaged")
    assert expect_continue(make, confirmed, confirmed) == 0

class Power(support.FlushIsFast):
    """Knows what is on the disk: the bytes of each file, and the names in
    each directory, from the last flush of each one"""

    def __init__(self):
        self.data = {}               # inode: bytes
        self.names = {}              # directory: {name: inode or link}
        self.paths = {}              # inode: path, to find it from a number
        for directory, _, names in os.walk("."):
            self._flush_directory(directory)
            for name in names:
                path = os.path.join(directory, name)
                if not os.path.islink(path):
                    self._flush_file(path)

    def _flush_directory(self, path):
        names = {}
        for entry in os.scandir(path):
            names[entry.name] = os.readlink(entry.path)  \
                if entry.is_symlink() else entry.inode()
        self.names[os.path.realpath(path)] = names

    def _flush_file(self, path):
        with open(path, "rb") as file:
            self.data[os.fstat(file.fileno()).st_ino] = file.read()

    def flush(self, file):
        inode = os.fstat(file).st_ino
        if inode not in self.paths or  \
            not os.path.exists(self.paths[inode]) or  \
            os.stat(self.paths[inode]).st_ino != inode:
            for directory, _, names in os.walk("."):
                for name in names:
                    path = os.path.join(directory, name)
                    self.paths[os.lstat(path).st_ino] = path
        self._flush_file(self.paths[inode])

    def flush_paths(self, pathnames):
        for path in pathnames:
            if os.path.isdir(path):
                self._flush_directory(path)
            else:
                self._flush_file(path)

    def fail(self, source, done):
        """Keep what is on the disk.  All else is kept, or not, in any order"""

        for directory, _, _ in list(os.walk(".", topdown=False)):
            names = self.names.get(os.path.realpath(directory), {})
            actual = {entry.name: entry for entry in os.scandir(directory)}
            for name in sorted({*names, *actual}):
                self._fail_name(directory, name, names.get(name),
                    actual.get(name), source, done)

    def _fail_name(self, directory, name, old, entry, source, done):
        path = os.path.join(directory, name)
        value = None
        if entry:
            value = os.readlink(path) if entry.is_symlink()  \
                else entry.inode()
        if value != old and source.random() < 0.5:
            done["names"] += 1
            if entry and entry.is_dir(follow_symlinks=False):
                shutil.rmtree(path)
            elif entry:
                os.remove(path)
            if isinstance(old, str):
                os.symlink(old, path)
            elif old is not None:
                with open(path, "wb") as file:
                    file.write(self.data.get(old, b""))
        elif entry and entry.is_file(follow_symlinks=False):
            with open(path, "rb") as file:
                data = file.read()
            safe = self.data.get(value, b"")
            if not data.startswith(safe):
                safe = b""           # the number of a removed file, reused
            tail = data[len(safe):]
            if not tail:
                return
            action = source.choice(["cut", "zero", "random", "part", "keep"])
            done[action] += 1
            place = source.randint(0, len(tail))
            tail = {
                "cut": tail[:place],
                "zero": bytes(len(tail)),
                "random": source.randbytes(len(tail)),
                "part": bytes(place) + tail[place:],
                "keep": tail}[action]
            with open(path, "r+b") as file:
                file.write(safe + tail)
                file.truncate()

def test_a_power_failure(make, tmp_path):
    source = random.Random(27)
    done = dict.fromkeys(
        ("names", "cut", "zero", "random", "part", "keep"), 0)
    confirmations = 0
    for round in range(80):
        path = tmp_path / str(round)
        path.mkdir()
        os.chdir(path)
        support.StorageFileImpl.initialize()
        confirmed = {}
        possible = {}
        for start in range(source.randint(2, 5)):
            host = Power()
            stop_at = source.randint(1, 60)

            class Stop(Exception):
                pass

            def count_call(function):
                def call(*arguments):
                    nonlocal stop_at
                    stop_at -= 1
                    if stop_at == 0:
                        if source.random() < 0.5:     # during, or before
                            function(*arguments)
                        raise Stop()
                    return function(*arguments)
                return call

            for name in ("write", "flush", "flush_paths", "replace"):
                setattr(host, name, count_call(getattr(host, name)))
            store = adding = None
            try:
                store = make(host, file_size=SIZE)
                expect(store, confirmed, possible)
                waits = {}
                for index in range(source.randint(1, 60)):
                    # The number is known before add(), which can flush
                    number = store._sequences["log"]._next_number
                    text = f"{start} {index} " + "é" * source.randint(0, 9)
                    assert number not in possible
                    possible[number] = text
                    waits[number] = text
                    adding = number
                    assert store.add("log", A, text) == number
                    adding = None
                    if source.random() < 0.3:
                        assert store.flush() is True,  \
                            store.check()["log"]["error"]
                        confirmed.update(waits)
                        waits = {}
                confirmations += len(confirmed)
            except Stop:
                pass
            if store:
                support.kill(store)
            host.fail(source, done)
            if adding is not None:   # no client knows its number
                reader = make(file_size=SIZE, read_only=True)
                if adding not in [r.number for r in reader.read("log")]:
                    possible.pop(adding)
        expect_continue(make, confirmed, possible)
        for name in ("summary", "changes"):
            assert os.path.islink(f"log/{name}")
        shutil.rmtree(path)
    print(f"power failures: {done}, confirmed: {confirmations}")
    assert min(done.values()) > 30 and confirmations > 700

def record_ranges(name):
    """(START, END) of each record in a file"""

    offset = 0
    result = []
    for piece in support.data_of(name).splitlines(keepends=True):
        result.append((offset, offset + len(piece)))
        offset += len(piece)
    return result

def attack(make, tmp_path, name, change, lost_maximum, is_start, counts):
    """Change the bytes of a file, read, and put the bytes back"""

    data = support.data_of(name)
    damaged = change(data)
    if damaged == data:
        return
    confirmed, possible = counts["records"], counts["records"]
    with open(f"log/{name}", "r+b") as file:
        file.write(damaged)
    reader = make(file_size=SIZE, read_only=True)
    lost = expect(reader, confirmed, possible, lost_maximum)
    problems = reader.check()["log"]["problems"]
    assert problems                                   # doctor reports it
    for source in (A, B):
        for record in reader.read("log", [source], 100):
            if record.source != "*":
                assert record.source == source
                assert possible[record.number] == record.payload
    if is_start:
        base = os.getcwd()
        copy_store(tmp_path, "copy")
        assert expect_continue(
            make, confirmed, possible, lost_maximum) == lost
        os.chdir(base)
        shutil.rmtree(tmp_path / "copy")
        counts["starts"] += 1
    with open(f"log/{name}", "r+b") as file:
        file.write(data)
    counts["damage"] += 1
    counts["lost"] += lost
    counts["lost_maximum"] = max(counts["lost_maximum"], lost)

def test_one_byte_changes(make, tmp_path):
    enter_base(tmp_path)
    source = random.Random(28)
    counts = dict(records=make_store(make), damage=0, lost=0,
        lost_maximum=0, starts=0)
    names = [*map(str, support.files()), "1.index", "summary"]
    for index in range(300):
        name = names[index % len(names)]
        is_record = name.isdigit()

        def change(data):
            place = source.randrange(len(data))
            byte = source.choice([source.randrange(256), 10, 48,
                data[place] ^ 1 << source.randrange(8)])
            if source.random() < 0.2:                 # the end of a line
                place = data.index(b"\n", data.rfind(b"\n", 0, place) + 1)
            return data[:place] + bytes([byte]) + data[place + 1:]

        attack(make, tmp_path, name, change, 2 if is_record else 0,
            index % 10 == 0, counts)
    counts.pop("records")
    print(f"bytes: {counts}")
    assert counts["damage"] > 250 and counts["lost"] > 100
    assert counts["lost_maximum"] == 2 and counts["starts"] > 20

def test_a_block_becomes_zero(make, tmp_path):
    enter_base(tmp_path)
    source = random.Random(29)
    counts = dict(records=make_store(make), damage=0, lost=0,
        lost_maximum=0, starts=0)
    names = [*map(str, support.files()), "1.index", "summary"]
    for index in range(160):
        name = names[index % len(names)]
        size = source.choice([64, 256, 512])
        place = source.randrange(0, len(support.data_of(name)), size)
        maximum = 0
        if name.isdigit():
            touched = [start for start, end in record_ranges(name)
                       if start < place + size and end > place]
            maximum = len(touched) + 1                # the line after it

        def change(data):
            end = min(place + size, len(data))
            return data[:place] + bytes(end - place) + data[end:]

        attack(make, tmp_path, name, change, maximum, index % 6 == 0, counts)
    counts.pop("records")
    print(f"blocks: {counts}")
    assert counts["damage"] > 140 and counts["lost"] > 200
    assert counts["starts"] > 20

def test_each_file_is_removed(make, tmp_path):
    enter_base(tmp_path)
    confirmed = make_store(make)
    names = sorted(name for name in os.listdir("log") if name != ".root")
    numbers = {name: [line.number for line in support.lines_of(name)
        if line.word == "record"] for name in map(str, support.files())}
    assert len(names) > 12 and {"summary", "changes", "0.index"} <= {*names}
    newest = support.files()[-1]
    lost = 0
    for name in names:
        for link in (True, False):
            copy_store(tmp_path, f"{name}_{link}")
            support.remove(name, link=link)
            count = len(numbers.get(name, []))
            reader = make(file_size=SIZE, read_only=True)
            assert expect(reader, confirmed, confirmed, count) == count
            if name == str(newest) and link:
                # No other file knows it.  The next start has a mark
                assert reader.check()["log"]["problems"] == []
            else:
                assert reader.check()["log"]["problems"]
            assert expect_continue(
                make, confirmed, confirmed, count) == count
            if name == str(newest):
                store = make(file_size=SIZE, read_only=True)
                assert store.check()["log"]["abrupt"]
            lost += count
    assert lost == 2 * len(confirmed)
    copy_store(tmp_path, "all")
    for name in names:                                # only text is left
        if not name.isdigit():
            support.remove(name)
    assert expect_continue(make, confirmed, confirmed) == 0
    print(f"files removed: {2 * len(names)}, records lost: {lost}")

def test_an_error_in_each_write_flush_and_rename(make, tmp_path):
    """Call number N gives an error, and "length" - 1 calls after it"""

    counts = {}
    for name in ("write", "flush", "flush_paths", "replace"):
        for length in (1, 3):
            for at in range(1, 1000, length):
                path = tmp_path / f"{name}_{length}_{at}"
                path.mkdir()
                os.chdir(path)
                errors = one_error(make, name, at, length)
                shutil.rmtree(path)
                if not errors:
                    break
                counts[name] = counts.get(name, 0) + errors
            assert at > 3
    print(f"errors: {counts}")
    assert counts["write"] > 50 and counts["flush"] > 50
    assert counts["flush_paths"] > 30 and counts["replace"] > 10

def one_error(make, name, at, length):
    class Host(support.Faulty):
        count = errors = 0

        def _call(self, function):
            if function == name:
                Host.count += 1
                if at <= Host.count < at + length:
                    Host.errors += 1
                    raise OSError(errno.EIO, "test")

        def write(self, file, data):
            if name == "write" and at <= Host.count + 1 < at + length:
                os.write(file, data[:len(data) * 2 // 3])
            super().write(file, data)

    confirmed = {}
    possible = {}
    waits = {}
    for start in range(3):
        store = make(Host(), file_size=SIZE)
        expect(store, confirmed, possible)
        for index in range(25):
            text = f"{start} {index}"
            number = store.add("log", A, text)
            assert number not in possible
            possible[number] = waits[number] = text
            if index % 3 == 0 and store.flush():
                confirmed.update(waits)
                waits = {}
        records = store.read("log")
        assert [r.payload for r in records if r.source != "*"][-25:] ==  \
            [f"{start} {index}" for index in range(25)]
        if start == 0:
            if store.close():
                confirmed.update(waits)
        else:
            support.kill(store)
        waits = {}
    expect_continue(make, confirmed, possible)
    assert len(confirmed) > 60
    return Host.errors

# --------------------------------------------------------------------------- #

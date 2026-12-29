# Notes
# ~~~~~
# A store for the records of the Recorder: log records, and the history of
# other Services.  A record is one S-expression on one line, in a sequence of
# numbered files for each kind.  The files are entries of a "Storage", which
# does not know what is in them.
#
# The contract is documentation/design/recorder/record_form.md.  The design
# is in recorder_mvp_plan.md, sections 4.2, "Store", and 4.15, "Damage and
# abrupt stops".
#
# Usage
# ~~~~~
#   os.chdir(STORE_DIRECTORY)        # the paths of "Storage" depend on it
#   StorageFileImpl.initialize()
#   storage = StorageFileImpl.create_storage(
#       "recorder_storage", register_service=False)
#   record_store = compose_instance(
#       RecordStoreFileImpl, record_store_args(storage))
#   record_store.add("log", "aiko/host/1201/0/log", "text")
#   record_store.flush()             # True: each record is on the disk
#   records = record_store.list("log", count=10)
#   record_store.close()
#
# To Do
# ~~~~~
# - update() and redact(), Epic E6

from abc import abstractmethod
import base64
from collections import deque, namedtuple
import errno
from datetime import datetime, timezone
import fcntl
import os
import re
import time
import zlib

from aiko_services.main.context import Interface, context_args
from aiko_services.main.utilities.parser import generate_symbol, parse

__all__ = [
    "FLAG_BINARY", "FLAG_ENDED", "KINDS", "Line", "Record", "RecordStore",
    "RecordStoreFileImpl", "history_line", "mark_line", "read_line",
    "record_line", "record_store_args", "update_line"
]

KINDS = ("log", "history")

FILE_SIZE = 8_388_608                # bytes: a file closes before it has more

# After an abrupt stop, the numbers continue this much higher.  It is more
# than the lines of one file (149,797, because the smallest line has 56
# bytes), plus the records that wait, plus the numbers with no record.  Thus
# a number that was lost, or that a client saw, is never used again
NUMBER_JUMP = 200_000
PENDING_LINES = 32_768               # records that wait for flush()
PENDING_SIZE = FILE_SIZE             # bytes
NUMBERS_SKIPPED = 16_384             # numbers with no record, for one fault

RETRY_MAXIMUM = 60.0                 # seconds between attempts after an error

FLAG_BINARY = "binary"               # the payload is bytes
FLAG_ENDED = "ended"                 # the process of the source ended here

# --------------------------------------------------------------------------- #
# Record form, section 1, "Lines"

# "values" has the values after AT, with DATA decoded
Line = namedtuple("Line", "word number at values")

_AT = r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{6})?\+00:00"
_RE_AT = re.compile(_AT, re.ASCII)
_RE_ESCAPE = re.compile(r"\\(.)", re.DOTALL)
_RE_NUMBER = re.compile(r"0|[1-9][0-9]*")

# The usual form of a log record, up to the text of DATA.  parse() reads each
# other form, and gives the same result for this one
_RE_USUAL = re.compile(
    rf"\((record|binary) (0|[1-9][0-9]*) ({_AT}) ([A-Za-z_][^\s()]*) (\d+):",
    re.ASCII)

_VALUES = {                          # number of values after AT
    "record": (2, ), "binary": (2, ), "history": (3, ), "redact": (2, 3),
    "update": (2, )
}
_MARK_VALUES = {"ended": 1, "stop": 0, "abrupt": 0, "redact": 2}

def _close_line(text):
    data = f"{text} ".encode()
    return b"%b%08x)\n" % (data, zlib.crc32(data))

def _data(text):
    if "\\" in text or "\n" in text:
        text = text.replace("\\", "\\\\").replace("\n", "\\n")
    return f"{len(text)}:{text}" if text else '""'

def _data_decode(text):
    if "\\" not in text:
        return text
    return _RE_ESCAPE.sub(
        lambda match: "\n" if match[1] == "n" else match[1], text)

def record_line(number, at, source, payload):
    """A "record" line for text, or a "binary" line for bytes"""

    word = "record"
    if isinstance(payload, bytes):
        word = "binary"
        payload = base64.b64encode(payload).decode()
    return _close_line(
        f"({word} {number} {at} {generate_symbol(source)} {_data(payload)}")

def history_line(number, at, source, key, value):
    return _close_line(f"(history {number} {at} {generate_symbol(source)} "
                       f"{generate_symbol(key)} {_data(value)}")

def update_line(number, at, target, value):
    return _close_line(f"(update {number} {at} {target} {_data(value)}")

def mark_line(number, at, mark, *values):
    """The mark "ended" has a source, and "redact" has a target and a list
    of (FILE, OFFSET, SIZE).  "stop" and "abrupt" have no value"""

    if mark == "ended":
        values = [generate_symbol(values[0])]
    elif mark == "redact":
        target, places = values
        places = " ".join(f"({' '.join(map(str, place))})" for place in places)
        values = [str(target), f"({places})"]
    return _close_line(" ".join([f"(mark {number} {at} {mark}", *values]))

def _read_text(line):
    """The text of a line up to its checksum, or None if the checksum is
    not correct.  "line" is bytes, with no new line character"""

    if line[-9:] != b"%08x)" % zlib.crc32(line[:-9]):
        return None
    try:
        return line[:-9].decode()
    except UnicodeDecodeError:
        return None

def read_line(line):
    """A Line, or None if the line is damaged.  A word that is not known is
    not damage: its Line has the word, and "values" is None"""

    text = _read_text(line)
    if text is None:
        return None
    try:
        usual = _RE_USUAL.match(text)
        if usual:
            word, number, at, source, length = usual.groups()
            number = int(number)
            data = text[usual.end():-1]
            if int(length) != len(data):
                return None
            values = [source, data]
        else:
            word, values = parse(f"{text})", dictionaries_flag=False)
            number, at = (values + [None, None])[:2]
            number = int(number) if _is_number(number) else None
            if not isinstance(at, str) or not _RE_AT.fullmatch(at):
                at = None
            values = values[2:]
        return _read_values(word, number, at, values)
    except (ValueError, RecursionError):
        return None

def _read_values(word, number, at, values):
    if word == "mark":
        mark = values[0] if values else None
        known = _MARK_VALUES.get(mark) if isinstance(mark, str) else None
        correct = known == len(values) - 1
        if mark == "redact" and correct:
            correct = _is_number(values[1]) and _are_places(values[2])
            values = [mark, int(values[1]), values[2]] if correct else values
        elif mark == "ended" and correct:
            correct = isinstance(values[1], str) and values[1] != ""
    else:
        known = _VALUES.get(word)
        correct = known is not None and len(values) in known and  \
            all(isinstance(value, str) for value in values)
        if correct:
            data = _data_decode(values[-1])
            if word == "binary":
                data = base64.b64decode(data, validate=True)
            values = [*values[:-1], data]
            if word == "update":
                correct = _is_number(values[0])
                values = [int(values[0]), data] if correct else values
    if known is None:
        return Line(word, number, at, None)
    if not correct or number is None or at is None:
        return None
    return Line(word, number, at, values)

def _is_number(value):
    return isinstance(value, str) and _RE_NUMBER.fullmatch(value) is not None

def _are_places(places):
    return isinstance(places, list) and all(
        isinstance(place, list) and len(place) == 3 and
        (place[0] == "changes" or _is_number(place[0])) and
        _is_number(place[1]) and _is_number(place[2]) for place in places)

def _source_of(line):
    """The source of a line, or None for a line that has no source"""

    if line.word in ("record", "binary", "history", "redact"):
        return line.values[0]
    if line.word == "mark" and line.values and line.values[0] == "ended":
        return line.values[1]
    return None

# --------------------------------------------------------------------------- #

class Record(namedtuple(
    "Record", "number at source key payload flag position")):
    """What list() gives.  "key" is None for the kind "log".  "flag" is None
    for a usual record.  "position" is None until the record is on the disk:
    a caller stores it, and does not interpret it"""

    __slots__ = ()

class RecordStore(Interface):
    """Keeps the records of the Recorder, in order of arrival.

    A local Interface: the Recorder calls it in its own process, on the
    event-loop thread.  No function is available on the bus.  A disk error
    raises nothing: flush() gives False, and the records wait"""

    Interface.default(
        "RecordStore", "aiko_services.main.record_store.RecordStoreFileImpl")

    @abstractmethod
    def add(self, kind, source, payload, key=None):
        """Add one record, and give its number.  "payload" is text, bytes or
        None, which marks that the process of the source ended.  "key" is
        for the kind "history" only.  The record waits for flush().

        None is given when the record is not stored: it is larger than a
        file, or too many records wait because the disk has an error"""

    @abstractmethod
    def list(self, kind, sources=None, count=None, after=None):
        """A list of Record, oldest first.  "sources" has exact names, and
        None is all of them.  "count" selects the newest records, and a mark
        is not counted.  Records that wait for flush() are included.

        "after" is the position of a record: the list starts with the record
        after it, and "count" then selects the oldest ones"""

    @abstractmethod
    def update(self, kind, changes):
        """Give stored records a new value.  "changes" has a list of
        (NUMBER, VALUE)"""

    @abstractmethod
    def redact(self, kind, numbers):
        """Remove the text of stored records permanently"""

    @abstractmethod
    def flush(self, kind=None):
        """Write each record that waits.  True only if all of them are on the
        disk.  None is each kind"""

    @abstractmethod
    def close(self):
        """Flush, and stop normally.  True only if all records are on the
        disk"""

    @abstractmethod
    def check(self, quick=False):
        """Examine the store, change nothing, and give a report"""

def record_store_args(storage, file_size=FILE_SIZE):
    """init_args for composing a RecordStoreFileImpl.  The current directory
    is the directory of the store, and stays so while the store is open"""

    return {**context_args(), "storage": storage, "file_size": file_size}

# --------------------------------------------------------------------------- #

class Host:
    """The functions of the operating system that the store uses.  A test
    replaces them, to make an error or a power failure"""

    def now(self):
        """The arrival time: UTC, always with microseconds"""

        return datetime.now(tz=timezone.utc).isoformat(
            timespec="microseconds")

    def monotonic(self):
        return time.monotonic()

    def write(self, file, data):
        view = memoryview(data)
        while view:
            view = view[os.write(file, view):]

    def flush(self, file):
        """On macOS, fsync() leaves the data in the memory of the disk.  A
        file system that has no F_FULLFSYNC, such as a network one, gets
        fsync()"""

        command = getattr(fcntl, "F_FULLFSYNC", None)
        if command is not None:
            try:
                fcntl.fcntl(file, command)
                return
            except OSError as error:
                if error.errno not in (
                    errno.EINVAL, errno.ENOTSUP, errno.ENOTTY):
                    raise
        os.fsync(file)

    def flush_paths(self, pathnames):
        """Flush directories, and then a file, the last one"""

        for pathname in pathnames:
            file = os.open(pathname, os.O_RDONLY)
            try:
                if pathname == pathnames[-1]:
                    self.flush(file)
                else:
                    os.fsync(file)
            finally:
                os.close(file)

    def replace(self, pathname, pathname_new):
        os.replace(pathname, pathname_new)

class RecordStoreFileImpl(RecordStore):
    """Records in files, which are entries of a Storage"""

    def __init__(self, context, storage, file_size=FILE_SIZE, host=None):
        host = host if host else Host()
        self._sequences = {
            kind: _Sequence(kind, storage, file_size, host) for kind in KINDS}

    def _sequence(self, kind):
        if kind not in self._sequences:
            raise ValueError(f"Record kind must be one of {KINDS}: {kind!r}")
        return self._sequences[kind]

    def add(self, kind, source, payload, key=None):
        sequence = self._sequence(kind)
        if (key is not None) != (kind == "history" and payload is not None):
            raise ValueError('Only a "history" record has a key')
        if kind == "history" and isinstance(payload, bytes):
            raise ValueError('The value of a "history" record must be text')
        return sequence.add(source, payload, key)

    def list(self, kind, sources=None, count=None, after=None):
        return self._sequence(kind).list(sources, count, after)

    def update(self, kind, changes):
        raise NotImplementedError("RecordStoreFileImpl.update(): Epic E6")

    def redact(self, kind, numbers):
        raise NotImplementedError("RecordStoreFileImpl.redact(): Epic E6")

    def flush(self, kind=None):
        sequences = [self._sequence(kind)] if kind  \
            else self._sequences.values()
        return all([sequence.flush() for sequence in sequences])

    def close(self):
        return all([
            sequence.close() for sequence in self._sequences.values()])

    def check(self, quick=False):
        raise NotImplementedError("RecordStoreFileImpl.check(): T2.5")

# --------------------------------------------------------------------------- #

class _Contents:
    """What one file has: its lines, numbers, times and sources"""

    def __init__(self, file):
        self.file = file
        self.size = 0
        self.lines = 0
        self.first = self.last = None            # numbers
        self.first_at = self.last_at = None      # the smallest, the largest
        self.sources = {}            # source: [COUNT, FIRST_AT, LAST_AT]
        self.damaged = 0
        self.is_stop = False         # the last line is a "stop" mark

    def add(self, line, size):
        """The next line of the file.  It is None if it is damaged"""

        self.size += size
        self.is_stop = False
        if line is None:
            self.damaged += 1
            return
        self.lines += 1
        if line.number is not None:
            if self.first is None:
                self.first = self.last = line.number
            self.last = max(self.last, line.number)
        if line.at is not None:
            self.first_at = min(self.first_at or line.at, line.at)
            self.last_at = max(self.last_at or line.at, line.at)
        self.is_stop = line.word == "mark" and line.values == ["stop"]
        source = _source_of(line)
        if source is not None:
            entry = self.sources.setdefault(source, [0, line.at, line.at])
            entry[0] += 1
            entry[1] = min(entry[1], line.at)
            entry[2] = max(entry[2], line.at)

_RE_FILE = re.compile(
    rf"\(file (\d+) (\d+) (\d+) (\d+) (\d+) ({_AT}) ({_AT}) \((.*)\) ",
    re.ASCII | re.DOTALL)
_RE_FILE_SOURCE = re.compile(
    rf"\(([A-Za-z_][^\s()]*) (\d+) ({_AT}) ({_AT})\)", re.ASCII)

def _file_line(contents):
    """The line of the summary for one file"""

    sources = " ".join(
        f"({generate_symbol(source)} {count} {first_at} {last_at})"
        for source, (count, first_at, last_at) in contents.sources.items())
    return _close_line(
        f"(file {contents.file} {contents.size} {contents.lines} "
        f"{contents.first} {contents.last} "
        f"{contents.first_at} {contents.last_at} ({sources})")

def _read_summary_line(line):
    """_Contents, or (NUMBER, AT) of a start, or None if it is damaged"""

    text = _read_text(line)
    if text is None:
        return None
    match = _RE_FILE.fullmatch(text)
    try:
        if not match:
            word, values = parse(f"{text})", dictionaries_flag=False)
            correct = word == "start" and _is_number(values[0]) and  \
                _RE_AT.fullmatch(values[1])
            return (int(values[0]), values[1]) if correct else None
        sources = _RE_FILE_SOURCE.findall(match[8])
        if " ".join(map("(%s %s %s %s)".__mod__, sources)) != match[8]:
            _, sources = parse(f"(x {match[8]})", dictionaries_flag=False)
        contents = _Contents(int(match[1]))
        contents.size, contents.lines, contents.first, contents.last =  \
            map(int, match.group(2, 3, 4, 5))
        contents.first_at, contents.last_at = match.group(6, 7)
        for source, count, first_at, last_at in sources:
            contents.sources[source] = [int(count), first_at, last_at]
        return contents
    except (IndexError, RecursionError, TypeError, ValueError):
        return None

# --------------------------------------------------------------------------- #

class _Sequence:
    """The numbered files of one kind, which operate as one long file.

    A record waits in "_pending" until flush().  A file gets lines only at
    its end, and only while each write and flush of it succeeds"""

    def __init__(self, kind, storage, file_size, host):
        self._kind = kind
        self._storage = storage
        self._file_size = file_size
        self._host = host
        self._root = os.path.realpath(os.getcwd())
        self._directory = os.path.join(self._root, kind)

        self._pending = deque()      # (Line, data) that waits for flush()
        self._pending_size = 0
        self._skipped = 0            # numbers with no record, in this fault
        self._not_stored = 0
        self._next_number = 0

        self._files = []             # the files that exist, oldest first
        self._highest = -1           # a new file gets the next number
        self._closed = {}            # file: _Contents, as in the summary
        self._starts = {}            # NUMBER: AT of each abrupt start
        self._summary_ok = False     # the summary on the disk is complete
        self._active = None          # _Contents of the file in use
        self._file = None            # its file descriptor
        self._failed = {}            # file: size that is on the disk

        self._error = None           # the state is "fault"
        self._retry_at = self._retry_delay = 0.0

    # A number leaves the store only after this process added a line to the
    # disk.  If not, a kill after a normal stop looks like a normal stop, and
    # the next process gives the same number to a different record
        self._exposed = False
        self._start()

# Start and stop: record form, section 3

    def _start(self):
        self._load()
        last = self._files[-1] if self._files else None
        numbers = [contents.last for contents in self._closed.values()]
        numbers += self._starts
        if last is not None and last not in self._closed:
            self._active = self._contents_of(last)
            if self._active.last is not None:
                numbers.append(self._active.last)
        in_use = self._active is not None and last == self._highest

        is_new = self._highest in (-1, 0) and not numbers and  \
            (self._highest == -1 and not self._has("summary")
             or in_use and self._active.damaged == 0)
        if is_new:
            self._summary_ok = self._has("summary")
        largest = max(numbers, default=-1)
        self._next_number = largest + 1
        if is_new or in_use and self._active.is_stop and  \
            self._active.last == largest:
            if in_use:
                self._continue_active()
        else:
            self._start_after_abrupt_stop(in_use)
        self.flush()

    def _continue_active(self):
        try:
            self._open_active()
        except OSError:                        # use the next file
            self._leave_active()

    def _leave_active(self):
        if self._active is not None:
            self._add_closed(self._active)
        self._active = None

    def _skip_lost_files(self, in_use):
        """If the newest files are lost, with their names, do not use their
        numbers again.  The summary has each file that closed, so each start
        after the last of them lost one file at most"""

        known = max([-1, *(
            contents.last for contents in self._closed.values())])
        self._highest += sum(number > known for number in self._starts)
        if not in_use:
            self._highest += 1

    def _start_after_abrupt_stop(self, in_use):
        if in_use and self._active.damaged == 0:
            self._continue_active()
        else:
            self._leave_active()
            self._skip_lost_files(in_use)
        self._next_number += NUMBER_JUMP
        at = self._host.now()
        self._starts[self._next_number] = at
        self._summary_ok = False
        self._append(mark_line(self._next_number, at, "abrupt"))

    def close(self):
        if self._pending or self._active is None or  \
            not self._active.is_stop:
            self._append(
                mark_line(self._next_number, self._host.now(), "stop"))
        result = self.flush()
        if not result:                         # one more attempt, now
            self._retry_at = 0.0
            result = self.flush()
        if self._file is not None:
            os.close(self._file)
            self._file = None
        return result

# Files, which are entries of Storage

    def _has(self, name):
        return os.path.lexists(os.path.join(self._directory, str(name)))

    def _path(self, name):
        return os.path.realpath(os.path.join(self._directory, str(name)))

    def _load(self):
        names = os.listdir(self._directory) if self._has("") else []
        files = [int(name) for name in names if _RE_NUMBER.fullmatch(name)]
        self._files = sorted(
            file for file in files if os.path.isfile(self._path(file)))
        self._load_summary()
        self._highest = max([-1, *files, *self._closed])

    def _load_summary(self):
        self._summary_ok = os.path.isfile(self._path("summary"))
        for line in self._pieces("summary"):
            entry = _read_summary_line(line[:-1])  \
                if line.endswith(b"\n") else None
            if entry is None:
                self._summary_ok = False
            elif isinstance(entry, _Contents):
                self._closed[entry.file] = entry
            else:
                self._starts[entry[0]] = entry[1]
        complete = self._summary_ok
        for file in self._files if not complete else self._files[:-1]:
            contents = self._closed.get(file)
            if contents and contents.size == self._size_of(file):
                continue
            if file != self._files[-1]:
                self._add_closed(self._contents_of(file))
        if not complete:
            for file in self._files:
                for _, line in self._scan(file):
                    if line and line.word == "mark" and  \
                        line.values == ["abrupt"]:
                        self._starts[line.number] = line.at

    def _add_closed(self, contents):
        """Put a file in the summary.  One with no correct line has no
        number, so it has no line there"""

        if contents.first is not None and contents.first_at is not None:
            self._closed[contents.file] = contents
            self._summary_ok = False

    def _size_of(self, file):
        try:
            return os.path.getsize(self._path(file))
        except OSError:
            return -1

    def _pieces(self, name):
        """The lines of a file, as bytes.  Only the byte 0a ends a line.  A
        file that is absent, or that cannot be read, has no lines"""

        try:
            with open(self._path(name), "rb") as file:
                data = file.read()
        except OSError:
            return []
        pieces = [piece + b"\n" for piece in data.split(b"\n")]
        pieces[-1] = pieces[-1][:-1]
        return pieces if pieces[-1] else pieces[:-1]

    def _scan(self, file):
        """(OFFSET, Line) for each line of a file.  A damaged one is None"""

        offset = 0
        for piece in self._pieces(file):
            yield offset, read_line(piece[:-1])  \
                if piece.endswith(b"\n") else None
            offset += len(piece)

    def _contents_of(self, file):
        contents = _Contents(file)
        for piece in self._pieces(file):
            contents.add(read_line(piece[:-1])
                if piece.endswith(b"\n") else None, len(piece))
        return contents

    def _create(self, name):
        """Make an entry, and flush the file, its link and the directories
        above it, before the file gets data"""

        if os.path.realpath(os.getcwd()) != self._root:
            raise OSError(errno.EINVAL,
                "The current directory is not the store", self._root)
        if not self._has(""):
            self._storage.create(self._kind)
            path = self._path("")
            self._host.flush_paths([*self._above(path), path])
        self._storage.add(f"{self._kind}/{name}")
        path = self._path(name)
        if not os.path.isfile(path):           # Storage gives no error
            raise OSError(errno.EIO, "Storage made no file", path)
        os.chmod(path, 0o600)
        self._host.flush_paths(
            [self._path(""), *self._above(path), path])

    def _above(self, path):
        directories = []
        while path != self._root and path != os.path.dirname(path):
            path = os.path.dirname(path)
            directories.append(path)
        return directories

    def _replace(self, name, data):
        """Write a complete file next to the real one, then change its name.
        A rename to the entry replaces the link of Storage"""

        if not self._has(name):
            self._create(name)
        path = self._path(name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        file = os.open(
            f"{path}.new", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            self._host.write(file, data)
            self._host.flush(file)
        finally:
            os.close(file)
        self._host.replace(f"{path}.new", path)
        self._host.flush_paths([os.path.dirname(path), path])

    def _append_to(self, name, data):
        file = os.open(self._path(name), os.O_WRONLY | os.O_APPEND)
        try:
            self._host.write(file, data)
            self._host.flush(file)
        finally:
            os.close(file)

# Write

    def add(self, source, payload, key):
        number = self._next_number
        at = self._host.now()
        if payload is None:
            data = mark_line(number, at, "ended", source)
        elif key is None:
            data = record_line(number, at, source, payload)
        else:
            data = history_line(number, at, source, key, payload)
        if len(data) > self._file_size:
            self._not_stored += 1
            return None
        if len(self._pending) >= PENDING_LINES or  \
            self._pending_size + len(data) > PENDING_SIZE:
            self._not_stored += 1
            if self._skipped < NUMBERS_SKIPPED:
                self._skipped += 1             # a reader sees absent records
                self._next_number += 1
            return None
        self._append(data)
        if not self._exposed:
            self.flush()
        return number

    def _append(self, data):
        self._pending.append((read_line(data[:-1]), data))
        self._pending_size += len(data)
        self._next_number += 1

    def flush(self):
        """After an error, the records go to the next file, with the same
        numbers.  The first write is then one record, so that a disk that
        always fails gets few bytes"""

        if not self._pending and self._summary_ok:
            return True
        if self._error and self._host.monotonic() < self._retry_at:
            return False
        try:
            if self._highest == -1:
                self._new_file()
            self._save_summary()
            while self._pending:
                self._write(1 if self._error else PENDING_LINES)
        except OSError as error:
            self._set_fault(error)
            return False
        self._error = None
        self._retry_delay = 0.0
        self._skipped = 0
        return True

    def _write(self, maximum):
        if self._file is None:
            self._new_file()
        active = self._active
        batch = []
        size = 0
        for line, data in self._pending:
            if len(batch) == maximum or  \
                active.size + size + len(data) > self._file_size:
                break
            batch.append((line, data))
            size += len(data)
        if not batch:
            self._close_file()
            return
        self._host.write(self._file, b"".join(data for _, data in batch))
        self._host.flush(self._file)
        for line, data in batch:
            active.add(line, len(data))
            self._pending.popleft()
        self._pending_size -= size
        self._error = None
        self._exposed = True

    def _set_fault(self, error):
        """Leave the file as it is: its state is not known after an error.
        A file that never got a byte is used again, so that a full disk does
        not make a new file for each attempt"""

        self._error = error
        self._retry_at = self._host.monotonic() + self._retry_delay
        self._retry_delay = min(
            max(1.0, 2 * self._retry_delay), RETRY_MAXIMUM)
        if self._file is None or self._size_of(self._active.file) == 0 and  \
            error.errno == errno.ENOSPC:
            return
        self._failed[self._active.file] = self._active.size
        try:
            os.close(self._file)
        except OSError:
            pass
        self._file = None
        self._add_closed(self._contents_of(self._active.file))
        self._active = None

    def _new_file(self):
        file = self._highest + 1
        try:
            self._create(file)
        finally:
            if self._has(file):
                self._highest = file
        self._files.append(file)
        self._active = _Contents(file)
        self._open_active()

    def _open_active(self):
        self._file = os.open(
            self._path(self._active.file), os.O_WRONLY | os.O_APPEND)

    def _close_file(self):
        os.close(self._file)
        self._file = None
        contents, self._active = self._active, None
        was_ok = self._summary_ok
        self._add_closed(contents)
        if was_ok and self._closed.get(contents.file) is contents:
            self._append_to("summary", _file_line(contents))
            self._summary_ok = True

    def _save_summary(self):
        if self._summary_ok:
            return
        lines = [(contents.last, 1, contents.file, _file_line(contents))
                 for contents in self._closed.values()]
        lines += [(number, 0, 0, _close_line(f"(start {number} {at}"))
                  for number, at in self._starts.items()]
        self._replace("summary", b"".join(line[-1] for line in sorted(lines)))
        self._summary_ok = True

# Read

    def list(self, sources, count, after):
        wanted = None if sources is None else set(sources)
        records = {}
        for position, line in self._lines():
            if after is not None and position and position <= tuple(after):
                continue
            if line and line.values is not None and  \
                line.number not in records:
                record = self._record(line, position)
                if record and (wanted is None or record.source in wanted):
                    records[line.number] = record
        records = [records[number] for number in sorted(records)]
        return _newest(records, count) if after is None  \
            else _oldest(records, count)

    def _lines(self):
        for file in self._files:
            size = self._failed.get(file)
            for offset, line in self._scan(file):
                if size is None or offset < size:
                    yield (file, offset), line
        if self._exposed:
            for line, _ in self._pending:
                yield None, line

    def _record(self, line, position):
        source = _source_of(line)
        if source is None:
            return None
        if line.word == "mark":
            return Record(line.number, line.at, source, None, None,
                FLAG_ENDED, position)
        key = line.values[1] if len(line.values) == 3 else None
        flag = FLAG_BINARY if line.word == "binary" else None
        return Record(line.number, line.at, source, key, line.values[-1],
            flag, position)

def _is_mark(record):
    return record.flag == FLAG_ENDED

def _oldest(records, count):
    """The oldest "count" records, and the marks before the last of them"""

    if count is None:
        return records
    for index, record in enumerate(records):
        if not _is_mark(record):
            count -= 1
            if count == 0:
                return records[:index + 1]
    return records

def _newest(records, count):
    """The newest "count" records, and the marks after the oldest of them"""

    if count is None:
        return records
    for index in range(len(records) - 1, -1, -1):
        if not _is_mark(records[index]):
            count -= 1
            if count == 0:
                return records[index:]
    return records

# --------------------------------------------------------------------------- #

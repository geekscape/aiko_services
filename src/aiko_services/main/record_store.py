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
#   records = record_store.read("log", count=10)
#   record_store.close()
#
# To Do
# ~~~~~
# - update() and redact(), Epic E6

from abc import abstractmethod
import base64
from bisect import bisect_left
from collections import deque, namedtuple
import errno
from datetime import datetime, timezone
import fcntl
import os
import re
import time
import zlib
from unicodedata import category

from aiko_services.main.context import Interface, context_args
from aiko_services.main.utilities.parser import generate_symbol, parse

__all__ = [
    "BEGINNING", "FLAG_ABRUPT", "FLAG_ABSENT", "FLAG_BINARY", "FLAG_ENDED",
    "FLAG_REDACTED", "FLAG_UPDATED", "KINDS", "Line", "Record", "RecordStore",
    "RecordStoreFileImpl", "history_line", "is_store_locked", "lock_store",
    "mark_line", "read_line", "record_line", "record_store_args",
    "update_line"
]

KINDS = ("log", "history")

FILE_SIZE = 8_388_608                # bytes: a file closes before it has more

# After an abrupt stop, the numbers continue this much higher.  A reader does
# not use it, because the mark has the number before the jump.  It is more
# than the lines of one file (149,797, because the smallest line has 56
# bytes), plus the records that wait, plus the numbers with no record.  Thus
# a number that was lost, or that a client saw, is never used again
NAME_SIZE = 256                      # characters of a source or a key
NUMBER_JUMP = 200_000
PENDING_LINES = 32_768               # records that wait for flush()
PENDING_SIZE = FILE_SIZE             # bytes
NUMBERS_SKIPPED = 16_384             # with no record, until the next write

RETRY_MAXIMUM = 60.0                 # seconds between attempts after an error

LOCK_NAME = "lock"
LOCK_TIMEOUT = 2.0                   # seconds for another process to end
STORE_VERSION = 1

STORAGE_PATHS = "_hyperspace_/tracked_paths"         # a file of Storage

BEGINNING = (0, -1, -1)              # the position before the first record

FLAG_BINARY = "binary"               # the payload is bytes
FLAG_UPDATED = "updated"             # "payload" is a later value
FLAG_REDACTED = "redacted"           # the payload was removed
FLAG_ENDED = "ended"                 # the process of the source ended here
FLAG_ABRUPT = "abrupt"               # the store stopped abruptly before this
FLAG_ABSENT = "absent"               # "payload" is how many records are absent
MARKS = (FLAG_ENDED, FLAG_ABRUPT, FLAG_ABSENT)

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
_MARK_VALUES = {"ended": 1, "stop": 0, "abrupt": 1, "redact": 2}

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
    of (FILE, OFFSET, SIZE).  "abrupt" has the largest number before it, or
    -1 if there is none.  "stop" has no value"""

    if mark == "ended":
        values = [generate_symbol(values[0])]
    elif mark == "abrupt":
        values = [_previous_write(values[0])]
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
    except (RecursionError, TypeError, ValueError):
        return None

def _read_values(word, number, at, values):
    if word == "mark":
        mark = values[0] if values else None
        known = _MARK_VALUES.get(mark) if isinstance(mark, str) else None
        correct = known == len(values) - 1
        if mark == "redact" and correct:
            correct = _is_number(values[1]) and _are_places(values[2])
            values = [mark, int(values[1]), values[2]] if correct else values
        elif mark == "abrupt" and correct:
            values = [mark, _previous_read(values[1], number)]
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

def _previous_write(previous):
    return "none" if previous < 0 else str(previous)

def _previous_read(value, number):
    """The largest number before an abrupt start, or -1 for "none".  The
    numbers between it and the number of the start were never records"""

    previous = -1 if value == "none" else int(value)
    if value != _previous_write(previous) or previous >= number:
        raise ValueError(f"Incorrect previous number: {value}")
    return previous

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
    """What read() gives.  "key" is None for the kind "log".  "flag" is None
    for a usual record.  "position" is None until the record is on the disk:
    a caller stores it, and does not interpret it.  A redacted record keeps
    its number, time, source and key, and its payload is None.

    "abrupt" and "absent" are for all sources, so their source is "*".  The
    number of "absent" is the first absent one"""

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
        file, or too many records wait because the disk has an error.

        A number is final only after flush() gives True.  Do not give it to a
        client before that: if no flush succeeds after a start, the next
        start can use the number again.

        "source" and "key" have 1 to 256 characters, with no control
        character and no colon at the end.  If not, it is a ValueError"""

    @abstractmethod
    def skip(self, kind):
        """A record that the caller does not store uses a number, so that
        read() shows an absent record.  At most 16,384 of them do this until
        the next flush() that writes a record"""

    @abstractmethod
    def list(self, kind):
        """The sources, as {SOURCE: (COUNT, FIRST_AT, LAST_AT)}.  COUNT has
        the lines of the source: its records, and its "ended" marks.  Records
        that wait for flush() are included, as in read()"""

    @abstractmethod
    def read(self, kind, sources=None, count=None, after=None):
        """A list of Record, oldest first.  "sources" has exact names, and
        None is all of them.  "count" selects the newest records, and a mark
        is not counted.  Records that wait for flush() are included, after
        the first flush() that succeeds.

        "after" is the position of a record: the list starts with the record
        after it, and "count" then selects the oldest ones.  BEGINNING is
        the position before the first record.

        If records after "after" are lost, a record with the flag "absent"
        shows how many, also when the file of the position is lost"""

    @abstractmethod
    def position(self, kind, at):
        """A position for read(), before each record that arrived at this
        time or later.  It is the start of a file, so earlier records can
        also be after it"""

    @abstractmethod
    def newest(self, kind, select, sources, count, files):
        """The newest "count" records of each of the newest sources, as a
        list of (SOURCE, [Record, ...]).  The source with the newest record
        is last, and records are oldest first, with no marks.

        "select(source)" is True for a source to give, "sources" is how many
        at most, and "files" is how many files to read, from the newest one.
        Thus a source with few records can have fewer than the store has"""

    @abstractmethod
    def update(self, kind, changes):
        """Give stored records a new value.  "changes" has a list of
        (NUMBER, VALUE).  VALUE is text, also for a record of bytes"""

    @abstractmethod
    def redact(self, kind, numbers):
        """Remove the text of stored records permanently"""

    @abstractmethod
    def flush(self, kind=None):
        """Write each record that waits.  True only if all of them are on the
        disk.  None is each kind"""

    @abstractmethod
    def waiting(self):
        """How many records wait for flush()"""

    @abstractmethod
    def close(self):
        """Flush, and stop normally.  True only if all records are on the
        disk"""

    @abstractmethod
    def check(self, quick=False):
        """Examine the store, change nothing, and give a report: for each
        kind, a dictionary with these names.

        files, size, lines     how much is stored
        sources                {SOURCE: (COUNT, FIRST_AT, LAST_AT)}
        damaged, absent        lines, and numbers with no record
        repeated, unknown      lines that a reader ignores
        abrupt                 (NUMBER, AT) of each start after an abrupt stop
        clock                  (NUMBER, AT) of each record before which the
                               clock went back
        incomplete             True if the last line of the newest file has
                               no end: a write that is not complete.  Its
                               line is also in "damaged" and "problems"
        problems               (NAME, TEXT) for each problem
        state, error           "storing" or "fault", and the last error
        pending, not_stored    records that wait, and that were refused

        "quick" reads the summary and the newest file only.  The first two
        lines are then complete, and "problems" has the files that are
        absent.  The others are what was found so far"""

def record_store_args(storage, file_size=FILE_SIZE, read_only=False):
    """init_args for composing a RecordStoreFileImpl.  The current directory
    is the directory of the store, and stays so while the store is open.

    With "read_only", the store writes nothing, also not an index, and
    another process can use the store at the same time"""

    return {**context_args(), "storage": storage, "file_size": file_size,
            "read_only": read_only}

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

# Record form, section 2.1, "Lock and version".  The operating system releases
# the lock when the process ends, also after a kill

def lock_store(pathname=LOCK_NAME):
    """Take the lock of the store in the current directory, and give its file
    descriptor.  To close it releases the lock.  A ValueError if another
    process has the lock, or if the store has a later version"""

    file = os.open(pathname, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        deadline = time.monotonic() + LOCK_TIMEOUT
        while True:
            try:
                fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() > deadline:
                    raise ValueError(
                        f'The store "{os.getcwd()}" is in use by another '
                        "process") from None
                time.sleep(0.05)
        line = os.pread(file, 256, 0).split(b"\n")[0]
        text = _read_text(line)
        if text is None:                       # new, or an abrupt stop
            os.ftruncate(file, 0)
            os.pwrite(file, _close_line(f"(store {STORE_VERSION}"), 0)
            Host().flush(file)
        else:
            _, values = parse(f"{text})")
            if values != [str(STORE_VERSION)]:
                raise ValueError(f'The store "{os.getcwd()}" has the version '
                    f"{' '.join(map(str, values))}, and this program can "
                    f"use version {STORE_VERSION}")
        return file
    except BaseException:
        os.close(file)
        raise

def store_version(pathname=LOCK_NAME):
    """The version of the store, as text.  None if it is not known, for
    example after an abrupt stop of the first start.  Nothing is written"""

    try:
        with open(pathname, "rb") as file:
            text = _read_text(file.read(256).split(b"\n")[0])
    except FileNotFoundError:
        return None
    return None if text is None  \
        else " ".join(map(str, parse(f"{text})")[1]))

def is_store_locked(pathname=LOCK_NAME):
    """True if a process has the lock.  Nothing is written"""

    try:
        file = os.open(pathname, os.O_RDONLY)
    except FileNotFoundError:
        return False
    try:
        fcntl.flock(file, fcntl.LOCK_SH | fcntl.LOCK_NB)
        return False
    except BlockingIOError:
        return True
    finally:
        os.close(file)

def _check_name(use, name):
    """A name from the bus is data in a line, and never a file name"""

    if not isinstance(name, str) or not 1 <= len(name) <= NAME_SIZE or  \
        name.endswith(":") or  \
        any(category(character) == "Cc" for character in name):
        raise ValueError(f"Incorrect {use} of a record: {name!r:.300}")
    name.encode("utf-8")                       # else a ValueError

class RecordStoreFileImpl(RecordStore):
    """Records in files, which are entries of a Storage"""

    def __init__(self, context, storage, file_size=FILE_SIZE,
        read_only=False, host=None):

        if file_size > FILE_SIZE:              # NUMBER_JUMP depends on it
            raise ValueError(f'"file_size" is larger than {FILE_SIZE}')
        self._read_only = read_only
        self._check_root()
        host = host if host else Host()
        self._sequences = {
            kind: _Sequence(kind, storage, file_size, read_only, host)
            for kind in KINDS}

    def _check_root(self):
        """Each entry goes through ".root", an absolute link.  Until a person
        changes it, the entries of a copied store lead to the original"""

        root = os.path.realpath(".root")
        if not os.path.islink(".root") or root != os.path.realpath("."):
            raise ValueError(
                f'"{os.getcwd()}" is not a store, or it was moved or copied: '
                f'its ".root" leads to "{root}".  To use the store at this '
                'location, run in this directory: ln -sfn "$PWD" .root')

    def _check_write(self):
        if self._read_only:
            raise ValueError("The store is open to read only")

    def _sequence(self, kind):
        if kind not in self._sequences:
            raise ValueError(f"Record kind must be one of {KINDS}: {kind!r}")
        return self._sequences[kind]

    def add(self, kind, source, payload, key=None):
        self._check_write()
        sequence = self._sequence(kind)
        if (key is not None) != (kind == "history" and payload is not None):
            raise ValueError('Only a "history" record has a key')
        if kind == "history" and isinstance(payload, bytes):
            raise ValueError('The value of a "history" record must be text')
        _check_name("source", source)
        if key is not None:
            _check_name("key", key)
        if isinstance(payload, str):
            payload.encode("utf-8")            # else a ValueError
        return sequence.add(source, payload, key)

    def skip(self, kind):
        self._check_write()
        self._sequence(kind).skip()

    def list(self, kind):
        return self._sequence(kind).list()

    def read(self, kind, sources=None, count=None, after=None):
        return self._sequence(kind).read(sources, count, after)

    def position(self, kind, at):
        return self._sequence(kind).position(at)

    def newest(self, kind, select, sources, count, files):
        return self._sequence(kind).newest(select, sources, count, files)

    def update(self, kind, changes):
        raise NotImplementedError("RecordStoreFileImpl.update(): Epic E6")

    def redact(self, kind, numbers):
        raise NotImplementedError("RecordStoreFileImpl.redact(): Epic E6")

    def flush(self, kind=None):
        if self._read_only:
            return True
        sequences = [self._sequence(kind)] if kind  \
            else self._sequences.values()
        return all([sequence.flush() for sequence in sequences])

    def waiting(self):
        return sum(len(sequence._pending)
                   for sequence in self._sequences.values())

    def close(self):
        if self._read_only:
            return True
        return all([
            sequence.close() for sequence in self._sequences.values()])

    def check(self, quick=False):
        return {kind: sequence.check(quick)
                for kind, sequence in self._sequences.items()}

# --------------------------------------------------------------------------- #

class _Contents:
    """What one file has: its lines, numbers, times and sources.  The index
    of a file has the offsets too, and its line in the summary does not"""

    def __init__(self, file):
        self.file = file
        self.size = 0
        self.lines = 0
        self.first = self.last = None            # numbers
        self.first_at = self.last_at = None      # the smallest, the largest
        self.sources = {}            # source: [COUNT, FIRST_AT, LAST_AT]
        self.offsets = {}            # source: offsets.  None: all others
        self.damaged = 0
        self.absent = 0              # numbers with no line, inside the file
        self.repeated = 0
        self.starts = {}             # NUMBER: (AT, PREVIOUS) of each abrupt
        self.is_stop = False         # the last line is a "stop" mark

    def add(self, line, size):
        """The next line of the file.  It is None if it is damaged"""

        offset = self.size
        self.size += size
        self.is_stop = False
        if line is None:
            self.damaged += 1
            return
        self.lines += 1
        is_mark = line.word == "mark" and line.values is not None
        previous = None
        if is_mark and line.values[0] == "abrupt":
            previous = line.values[1]
            self.starts[line.number] = (line.at, previous)
        if line.number is not None:
            self._add_number(line.number, previous)
        if line.at is not None:
            self.first_at = min(self.first_at or line.at, line.at)
            self.last_at = max(self.last_at or line.at, line.at)
        self.is_stop = is_mark and line.values[0] == "stop"
        source = _source_of(line)
        self.offsets.setdefault(source, []).append(offset)
        if source is not None:
            entry = self.sources.setdefault(source, [0, line.at, line.at])
            entry[0] += 1
            entry[1] = min(entry[1], line.at)
            entry[2] = max(entry[2], line.at)

    def _add_number(self, number, previous):
        if self.first is None:
            self.first = self.last = number
        elif number <= self.last:
            self.repeated += 1
        else:
            if previous is None:
                previous = number - 1
            self.absent += max(0, previous - self.last)
            self.last = number

    def is_complete(self):
        """Each number from the first to the last has a line"""

        return self.last - self.first + 1 == self.lines

    def omits_no_line(self):
        """With no absent record, each number has a line, or an abrupt start
        goes over it.  An index that omits a record can agree with itself,
        but not with this"""

        jumps = sum(number - max(previous + 1, self.first)
                    for number, (_, previous) in self.starts.items())
        return self.absent > 0 or  \
            self.last - self.first + 1 == self.lines + jumps

    def summary(self):
        """The same, with no offsets"""

        result = _Contents(self.file)
        result.__dict__.update(self.__dict__, offsets={})
        return result

# Record form, section 2.2, "Index"

_RE_INDEX = re.compile(
    r"\(index (\d+) (\d+) (\d+) (\d+) (\d+) (\d+) (\d+) ", re.ASCII)
_RE_INDEX_SOURCE = re.compile(
    rf"\(source ([A-Za-z_][^\s()]*) (\d+) ({_AT}) ({_AT}) \(([0-9 ]+)\) ",
    re.ASCII)

def _index_lines(contents):
    lines = [_close_line(
        f"(index {contents.file} {contents.size} {contents.lines} "
        f"{contents.first} {contents.last} {len(contents.sources)} "
        f"{contents.absent + contents.damaged}")]
    for source, (count, first_at, last_at) in contents.sources.items():
        offsets = " ".join(map(str, contents.offsets[source]))
        lines.append(_close_line(
            f"(source {generate_symbol(source)} {count} {first_at} {last_at} "
            f"({offsets})"))
    offsets = contents.offsets.get(None, [])
    lines.append(_close_line(
        f"(other {len(offsets)} ({' '.join(map(str, offsets))})"))
    return b"".join(lines)

def _read_index(pieces):
    """_Contents, or None if the index is not correct.  It has no times and
    no abrupt marks for the lines with no source"""

    texts = [_read_text(piece[:-1]) if piece.endswith(b"\n") else None
             for piece in pieces]
    if len(texts) < 2 or None in texts:
        return None
    match = _RE_INDEX.fullmatch(texts[0])
    if not match:
        return None
    file, size, lines, first, last, sources, absent =  \
        map(int, match.groups())
    contents = _Contents(file)
    contents.size, contents.lines, contents.absent = size, lines, absent
    contents.first, contents.last = first, last
    try:
        for text in texts[1:-1]:
            match = _RE_INDEX_SOURCE.fullmatch(text)
            if match:
                source, count, first_at, last_at, offsets = match.groups()
                offsets = offsets.split(" ")
            else:
                _, values = parse(f"{text})", dictionaries_flag=False)
                source, count, first_at, last_at, offsets = values
            contents.sources[source] = [int(count), first_at, last_at]
            contents.offsets[source] = list(map(int, offsets))
        word, (count, offsets) = parse(
            f"{texts[-1]})", dictionaries_flag=False)
        contents.offsets[None] = list(map(int, offsets))
        count = int(count)
    except (RecursionError, TypeError, ValueError):
        return None
    counts = [entry[0] for entry in contents.sources.values()]
    is_correct = word == "other" and len(contents.sources) == sources and  \
        [*counts, count] ==  \
            [len(offsets) for offsets in contents.offsets.values()] and  \
        sum(counts) + count == lines
    return contents if is_correct else None

# Record form, section 2.3, "Summary"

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
    """_Contents, or (NUMBER, (AT, PREVIOUS)) of a start, or None if the line
    is damaged"""

    text = _read_text(line)
    if text is None:
        return None
    match = _RE_FILE.fullmatch(text)
    try:
        if not match:
            word, values = parse(f"{text})", dictionaries_flag=False)
            correct = word == "start" and _is_number(values[0]) and  \
                _RE_AT.fullmatch(values[1]) and len(values) == 3
            if not correct:
                return None
            number = int(values[0])
            return number, (values[1], _previous_read(values[2], number))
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

    def __init__(self, kind, storage, file_size, read_only, host):
        self._kind = kind
        self._storage = storage
        self._file_size = file_size
        self._read_only = read_only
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
        self._starts = {}            # NUMBER: (AT, PREVIOUS) of each abrupt
        self._starts_sorted = []
        self._summary_ok = False     # the summary on the disk is complete
        self._summary_id = None      # what _load() read, for "read_only"
        self._changes = {}           # NUMBER: the line of an update or redact
        self._changes_ok = False     # "changes" on the disk is complete
        self._updated = {}           # NUMBER of a record: its value
        self._redacted = set()       # numbers of records
        self._found = {}             # file: (damaged, absent) lines
        self._totals = None          # list() of the closed files
        self._active = None          # _Contents of the file in use
        self._file = None            # its file descriptor
        self._failed = {}            # file: size that is on the disk

        self._error = None           # the state is "fault"
        self._retry_at = self._retry_delay = 0.0

    # A number leaves the store only after this process added a line to the
    # disk.  If not, a kill after a normal stop looks like a normal stop, and
    # the next process gives the same number to a different record
        self._exposed = False
        if not read_only:
            self._start()

# Start and stop: record form, section 3

    def _start(self):
        if self._has("") and not self._is_category_correct():
            try:
                self._create_category()        # or no entry in it opens
            except OSError as error:
                self._set_fault(error)
        self._load()
        last = self._files[-1] if self._files else None
        numbers = [contents.last for contents in self._closed.values()]
        if last is not None and last not in self._closed:
            self._active = self._contents_of(last)
            if self._active.last is not None:
                numbers.append(self._active.last)
        numbers += self._changes
        numbers += [_target_of(_read_piece(piece))
                    for piece in self._changes.values()]
        in_use = self._active is not None and last == self._highest

        # The "start" line in the summary comes before the mark.  A kill
        # between them leaves a number that was never a line
        previous = max(numbers, default=-1)
        newest = max(self._starts, default=-1)
        if newest > previous:
            previous = max(previous, self._starts[newest][1])
            numbers.append(newest)

        # The summary is on the disk before the first record.  If it is there
        # and no line is, then lines were lost
        is_new = self._highest in (-1, 0) and not numbers and  \
            not self._has("summary") and  \
            (not in_use or self._active.damaged == 0)
        if is_new:
            self._summary_ok = os.path.isfile(self._path("summary"))
            self._changes_ok = os.path.isfile(self._path("changes"))
        largest = max(numbers, default=-1)
        self._next_number = largest + 1
        if is_new or in_use and self._active.is_stop and  \
            self._active.last == largest:
            if in_use and self._active.damaged == 0:
                self._continue_active()
            else:
                self._leave_active()
        else:
            self._start_after_abrupt_stop(in_use, previous)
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

    def _start_after_abrupt_stop(self, in_use, previous):
        """"previous" is the largest number of a line"""

        if in_use and self._active.damaged == 0:
            self._continue_active()
        else:
            self._leave_active()
            self._skip_lost_files(in_use)
        self._next_number += NUMBER_JUMP
        at = self._host.now()
        self._starts[self._next_number] = (at, previous)
        self._summary_ok = False
        self._append(mark_line(self._next_number, at, "abrupt", previous))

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
        ids = [self._id_of(name) for name in ("summary", "changes")]
        if self._summary_id != ids:            # "read_only" loads often
            self._summary_id = ids
            self._load_summary()
            self._load_changes()
        self._complete_summary()
        self._highest = max([-1, *files, *self._closed])

    def _id_of(self, name):
        try:
            status = os.stat(self._path(name))
            return status.st_ino, status.st_size, status.st_mtime_ns
        except OSError:
            return None

    def _load_summary(self):
        self._closed = {}
        self._totals = None
        self._starts = {}
        self._summary_ok = os.path.isfile(self._path("summary"))
        for piece in self._pieces("summary"):
            entry = _read_summary_line(piece[:-1])  \
                if piece.endswith(b"\n") else None
            if entry is None:
                self._summary_ok = False
            elif isinstance(entry, _Contents):
                self._closed[entry.file] = entry
            else:
                self._starts[entry[0]] = entry[1]
        if not self._summary_ok:
            for file in self._files:
                self._starts.update(self._index_of(file).starts)

    def _complete_summary(self):
        """Each file but the last one is closed, so it is in the summary"""

        for file in self._files[:-1]:
            contents = self._closed.get(file)
            if not contents or contents.size != self._size_of(file):
                self._closed.pop(file, None)
                self._add_closed(self._index_of(file))

    def _load_changes(self):
        """The last file can have a change that "changes" does not have.  An
        older file has one only if "changes" lost it, also at the end of a
        line.  The summary shows which files can have a change"""

        self._changes = {}
        self._changes_ok = os.path.isfile(self._path("changes"))
        for piece in self._pieces("changes"):
            line = read_line(piece[:-1]) if piece.endswith(b"\n") else None
            if line is None:
                self._changes_ok = False
            elif line.number is not None:
                self._changes[line.number] = piece
        for file in self._files:
            for piece in self._changes_in(file):
                number = read_line(piece[:-1]).number
                if number not in self._changes:
                    self._changes[number] = piece
                    self._changes_ok = False
        self._updated = {}
        self._redacted = set()
        for number, piece in sorted(self._changes.items()):
            line = _read_piece(piece)
            if line.word == "update":          # the largest number is last
                self._updated[line.values[0]] = line.values[1]
            elif _target_of(line) >= 0:
                self._redacted.add(line.values[1])

    def _changes_in(self, file):
        contents = self._closed.get(file)
        if contents and contents.size == self._size_of(file):
            others = contents.lines -  \
                sum(entry[0] for entry in contents.sources.values())
            others -= sum(contents.first <= number <= contents.last
                          for number in self._starts)
            if others <= 0:
                return []
        offsets = self._index_of(file).offsets.get(None, [])
        return [piece for _, piece in self._pieces_at(file, offsets)
                if _target_of(read_line(piece[:-1])) >= 0]

    def _add_closed(self, contents):
        """Put a file in the summary.  One with no correct line has no
        number, so it has no line there"""

        if contents.first is not None and contents.first_at is not None:
            self._closed[contents.file] = contents.summary()
            self._totals = None
            self._summary_ok = False

    def _size_of(self, file):
        try:
            return os.path.getsize(self._path(file))
        except OSError:
            return -1

    def _pieces(self, name, start=0):
        """The lines of a file, as bytes.  Only the byte 0a ends a line.  If
        the disk gives an error, the last piece is empty, and not a line"""

        try:
            with open(self._path(name), "rb") as file:
                file.seek(start)
                yield from file
        except FileNotFoundError:
            return
        except OSError:
            yield b""

    def _pieces_at(self, name, offsets):
        """(OFFSET, the line there) for each offset"""

        if not offsets:
            return []
        try:
            with open(self._path(name), "rb") as file:
                result = []
                for offset in offsets:
                    file.seek(offset)
                    result.append((offset, file.readline()))
                return result
        except OSError:
            return [(offset, b"") for offset in offsets]

    def _contents_of(self, file):
        """Read the complete file"""

        contents = _Contents(file)
        for piece in self._pieces(file):
            contents.add(_read_piece(piece), len(piece))
        self._found[file] = (contents.damaged, contents.absent)
        return contents

    def _index_of(self, file):
        """_Contents with offsets.  If the index is absent or not correct,
        make it again from the file"""

        contents = self._load_index(file)
        if contents is None:
            contents = self._contents_of(file)
            if file in self._closed or file in self._files[:-1]:
                self._save_index(contents)
        return contents

    def _load_index(self, file):
        contents = _read_index(list(self._pieces(f"{file}.index")))
        if contents is None or contents.file != file or  \
            contents.size != self._size_of(file):
            return None
        for entry in contents.sources.values():
            contents.first_at = min(contents.first_at or entry[1], entry[1])
            contents.last_at = max(contents.last_at or entry[2], entry[2])
        for _, piece in self._pieces_at(file, contents.offsets[None]):
            line = _read_piece(piece)
            if line is None or _source_of(line) is not None:
                return None
            if line.at is not None:
                contents.first_at = min(contents.first_at or line.at, line.at)
                contents.last_at = max(contents.last_at or line.at, line.at)
            if line.word == "mark" and line.values and  \
                line.values[0] == "abrupt":
                contents.starts[line.number] = (line.at, line.values[1])
        return contents if contents.omits_no_line() else None

    def _save_index(self, contents):
        """An index makes a read faster, and nothing else.  After an error,
        the next read makes it again"""

        if self._read_only or contents.first is None:
            return
        try:
            self._replace(f"{contents.file}.index", _index_lines(contents))
        except OSError:
            pass

    def _create(self, name):
        """Make an entry, and flush the file, its link and the directories
        above it, before the file gets data"""

        if os.path.realpath(os.getcwd()) != self._root:
            raise OSError(errno.EINVAL,
                "The current directory is not the store", self._root)
        if not self._is_category_correct():
            self._create_category()
        self._use_storage(self._storage.add, f"{self._kind}/{name}")
        path = self._path(name)
        if not os.path.isfile(path):           # Storage gives no error
            raise OSError(errno.EIO, "Storage made no file", path)
        os.chmod(path, 0o600)
        self._host.flush_paths(
            [self._path(""), *self._above(path), path])

    def _is_category_correct(self):
        return os.path.isdir(self._kind) and  \
            os.path.realpath(f"{self._kind}/.root") == self._root

    def _create_category(self):
        """After a power failure in the first start, the link can be on the
        disk, and not its directory or the ".root" in it.  Storage then
        gives an error for each entry.  Make the part that is absent"""

        if not os.path.lexists(self._kind):
            self._use_storage(self._storage.create, self._kind)
        path = self._path("")
        os.makedirs(path, exist_ok=True)
        link = os.path.join(path, ".root")
        if not os.path.lexists(link):
            os.symlink(os.path.relpath(
                os.path.join(self._root, ".root"), path), link)
        self._host.flush_paths([path, *self._above(path), path])

    def _use_storage(self, function, name):
        """Storage reads its list of paths each time, and a damaged list is
        an error for each new entry.  It uses the list only to select a path
        that is not in use, and examines the path too.  So put a damaged list
        aside, and Storage starts a new one"""

        try:
            function(name)
        except UnicodeDecodeError:
            path = os.path.join(self._root, STORAGE_PATHS)
            os.replace(path, f"{path}.damaged")
            function(name)

    def _above(self, path):
        directories = []
        while path != self._root and path != os.path.dirname(path):
            path = os.path.dirname(path)
            directories.append(path)
        return directories

    def _replace(self, name, data):
        """Write a complete file next to the real one, then change its name.
        A rename to the entry replaces the link of Storage"""

        if not self._has(name) or not self._is_category_correct():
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
        if self._is_full(data) and not self._error:
            self.flush()                       # they arrived in one period
        if self._is_full(data):
            self._not_stored += 1
            self.skip()
            return None
        self._append(data)
        if not self._exposed:
            self.flush()
        return number

    def skip(self):
        if self._skipped < NUMBERS_SKIPPED:
            self._skipped += 1                 # a reader sees absent records
            self._next_number += 1

    def _is_full(self, data):
        return len(self._pending) >= PENDING_LINES or  \
            self._pending_size + len(data) > PENDING_SIZE

    def _append(self, data):
        self._pending.append((read_line(data[:-1]), data))
        self._pending_size += len(data)
        self._next_number += 1

    def flush(self):
        """After an error, the records go to the next file, with the same
        numbers.  The first write is then one record, so that a disk that
        always fails gets few bytes"""

        if not self._pending and self._summary_ok and self._changes_ok:
            return True
        if self._error and self._host.monotonic() < self._retry_at:
            return False
        try:
            if self._highest == -1:
                self._new_file()
            self._save_changes()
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
        self._save_index(contents)
        was_ok = self._summary_ok
        self._add_closed(contents)
        if was_ok and not self._summary_ok:
            self._append_to("summary", _file_line(contents))
            self._summary_ok = True

    def _save_changes(self):
        if not self._changes_ok:
            self._replace("changes", b"".join(
                piece for _, piece in sorted(self._changes.items())))
            self._changes_ok = True

    def _save_summary(self):
        if self._summary_ok:
            return
        lines = []
        starts = [(number, _close_line(
                      f"(start {number} {at} {_previous_write(previous)}"))
                  for number, (at, previous) in self._starts.items()]
        starts.sort(reverse=True)
        for file, contents in sorted(self._closed.items()):
            while starts and starts[-1][0] <= contents.last:
                lines.append(starts.pop()[1])
            lines.append(_file_line(contents))
        lines += [start for _, start in reversed(starts)]
        self._replace("summary", b"".join(lines))
        self._summary_ok = True

# Read

    def list(self):
        """The closed files are many, and change seldom, so their total is
        in memory"""

        if self._read_only:
            self._load()
        if self._totals is None:
            self._totals = {}
            for contents in self._closed.values():
                _add_sources(self._totals, contents.sources)
        sources = dict(self._totals)
        for file in self._files:
            if self._active and self._active.file == file:
                _add_sources(sources, self._active.sources)
            elif file not in self._closed:
                _add_sources(sources, self._contents_of(file).sources)
        if self._exposed:
            for line, _ in self._pending:
                source = _source_of(line)
                if source is not None:
                    _add_sources(sources, {source: (1, line.at, line.at)})
        return sources

    def read(self, sources, count, after):
        if self._read_only:
            self._load()
        if count is not None and count < 1:
            return []
        view = _View(None if sources is None else set(sources), count)
        if self._exposed:
            for line, _ in self._pending:
                view.add(line, None)
        if after is None:
            self._read_newest(view)
        else:
            self._read_after(view, *after)
        records = view.records
        for first, last, at in view.gaps(self._starts, self._changes):
            if not isinstance(at, str):        # the first correct line in it
                at = next((line.at for _, line in self._lines_of(at)
                           if line and line.number is not None), None)
            records[first] = Record(first, at, "*", None, last - first + 1,
                FLAG_ABSENT, None)
        records = [self._apply_changes(records[number])
                   for number in sorted(records)]
        if self._kind == "history":
            records = [record._replace(key="*") if record.source == "*"
                       else record for record in records]
        return _newest(records, count) if after is None  \
            else _oldest(records, count)

    def position(self, at):
        if self._read_only:
            self._load()
        position = BEGINNING
        for file in self._files:
            contents = self._closed.get(file)
            if not contents:                   # the file in use, or damaged
                break
            if contents.last_at >= at:
                return file, -1, contents.first - 1
            position = file + 1, -1, contents.last
        return position

    def newest(self, select, sources, count, files):
        if self._read_only:
            self._load()
        found = {}                             # source: {number: Record}
        for file in self._files[::-1][:files]:
            contents = self._active  \
                if self._active and self._active.file == file  \
                else self._index_of(file)
            order = sorted(((offsets[-1], source)
                for source, offsets in contents.offsets.items()
                if source is not None and offsets), reverse=True)
            for _, source in order:
                if source not in found and len(found) < sources and  \
                    select(source):
                    found[source] = {}
            for source, records in found.items():
                self._newest_in(
                    file, source, contents.offsets.get(source), count, records)
            if len(found) == sources and  \
                all(len(records) >= count for records in found.values()):
                break
        result = [(source, [self._apply_changes(records[number])
                            for number in sorted(records)[-count:]])
                  for source, records in found.items() if records]
        return sorted(result, key=lambda item: item[1][-1].number)

    def _newest_in(self, file, source, offsets, count, records):
        """Add the newest records of the source in this file"""

        while offsets and len(records) < count:
            need = count - len(records)        # some of them can be marks
            pieces = self._pieces_at(file, offsets[-need:])
            offsets = offsets[:-need]
            for offset, piece in reversed(pieces):
                line = _read_piece(piece)
                if line and line.word != "mark" and  \
                    _source_of(line) == source and  \
                    offset < self._failed.get(file, offset + 1):
                    records.setdefault(line.number,
                        _record_of(line, (file, offset, line.number)))

    def _apply_changes(self, record):
        """A redact is final: an update has no effect, whatever its number"""

        if record.flag in MARKS:
            return record
        if record.flag == FLAG_REDACTED or record.number in self._redacted:
            return record._replace(payload=None, flag=FLAG_REDACTED)
        if record.number in self._updated:
            return record._replace(
                payload=self._updated[record.number], flag=FLAG_UPDATED)
        return record

    def _read_newest(self, view):
        """From the newest file back, until there are enough records.  After
        an error, two files can have the same numbers.  Then read both"""

        for file in reversed(self._files):
            contents = self._closed.get(file)
            if view.is_enough() and contents and  \
                contents.last < view.first_number():
                return
            self._read_file(view, file, contents)
        if not view.is_part:
            view.low = 0

    def _read_after(self, view, file_after, offset, number):
        view.start_after(number)
        for file in self._files:
            if file < file_after:
                continue
            contents = self._closed.get(file)
            if view.is_enough() and contents and  \
                contents.first > view.last_number():
                return
            if file == file_after and offset >= 0:
                pieces = self._pieces(file, offset)
                size = len(next(pieces, b""))
                self._read_forward(view, file, pieces, offset + size)
            else:
                self._read_file(view, file, contents, is_newest=False)

    def _lines_of(self, file):
        offset = 0
        for piece in self._pieces(file):
            yield offset, _read_piece(piece)
            offset += len(piece)

    def _read_file(self, view, file, contents, is_newest=True):
        if view.sources is not None:
            if contents and contents.is_complete() and  \
                view.sources.isdisjoint(contents.sources) and  \
                not self._has_start(contents):
                view.cover(contents.first, contents.last, file)
                return
            index = None
            if contents:
                index = self._index_of(file)
            elif self._active and self._active.file == file:
                index = self._active
            if index and self._read_with_index(view, file, index, is_newest):
                return
        if is_newest:
            self._read_back(view, file)
        else:
            self._read_forward(view, file, self._pieces(file), 0)

    def _has_start(self, contents):
        """An abrupt mark is for all sources"""

        if len(self._starts_sorted) != len(self._starts):
            self._starts_sorted = sorted(self._starts)
        index = bisect_left(self._starts_sorted, contents.first)
        return index < len(self._starts_sorted) and  \
            self._starts_sorted[index] <= contents.last

    def _read_with_index(self, view, file, index, is_newest):
        """Read only the lines of the sources, and the marks.  False if the
        complete file is necessary: records are absent, or the index is not
        correct"""

        if index.first is None or index.absent or index.damaged:
            return False
        if is_newest and view.is_enough() and index is self._active:
            view.is_part = True                # the records that wait
            return True
        offsets = sorted(offset for source in view.sources
            for offset in index.offsets.get(source, ()))
        need = view.need() if is_newest else None
        while need is not None and need < len(offsets):
            if not self._read_offsets(view, file, index, offsets[-need:]):
                return False
            if view.is_enough():
                view.is_part = True
                return True
            need *= 2                          # some of them were marks
        return self._read_offsets(view, file, index, offsets, is_all=True)

    def _read_offsets(self, view, file, index, offsets, is_all=False):
        others = index.offsets.get(None, [])
        if not is_all:
            others = [offset for offset in others if offset > offsets[0]]
        lines = []
        for offset, piece in self._pieces_at(file, sorted(offsets + others)):
            line = _read_piece(piece)
            if line is None or _source_of(line) not in (None, *view.sources):
                if index is not self._active:  # make both again
                    contents = self._contents_of(file)
                    self._save_index(contents)
                    self._add_closed(contents)
                return False
            lines.append((offset, line))
        first = index.first if is_all else lines[0][1].number
        view.cover(first, index.last, file)
        for offset, line in lines:
            self._view_add(view, line, file, offset)
        return True

    def _read_back(self, view, file):
        pieces = []
        offset = 0
        for piece in self._pieces(file):
            pieces.append((offset, piece))
            offset += len(piece)
        for offset, piece in reversed(pieces):
            if view.is_enough():
                view.is_part = True
                return
            self._view_add(view, _read_piece(piece), file, offset, True)

    def _read_forward(self, view, file, pieces, offset):
        for piece in pieces:
            if view.is_enough():
                return
            self._view_add(view, _read_piece(piece), file, offset, True)
            offset += len(piece)

    def _view_add(self, view, line, file, offset, is_covered=False):
        """After an error, only the first part of a file is on the disk"""

        if line and line.number is not None:
            if offset < self._failed.get(file, offset + 1):
                view.add(line, (file, offset, line.number))
            elif is_covered:
                view.cover(line.number, line.number, line.at)

# Examine

    def check(self, quick):
        if self._read_only:
            self._load()
        report = {name: 0 for name in ("files", "size", "lines", "damaged",
            "absent", "repeated", "unknown", "pending", "not_stored")}
        report.update(sources={}, abrupt=[
            (number, at) for number, (at, _) in sorted(self._starts.items())],
            clock=[], problems=[], error=None, state="storing",
            incomplete=False)
        report.update(files=len(self._files), pending=len(self._pending),
            not_stored=self._not_stored)
        if self._error:
            report.update(state="fault", error=str(self._error))
        found = dict(self._found)
        for file in self._files:
            contents = self._closed.get(file)
            if not quick:
                contents = self._check_file(file, report)
            elif contents is None:
                contents = self._active  \
                    if self._active and self._active.file == file  \
                    else self._contents_of(file)
            _add_to_report(report, contents)
        self._check_names(report)
        if quick:
            report["problems"] += [
                (f"{file}.index", "absent") for file in self._files[:-1]
                if not os.path.isfile(self._path(f"{file}.index"))]
            report["damaged"] = sum(count for count, _ in found.values())
            report["absent"] = sum(count for _, count in found.values())
        else:
            gaps = _View(set(), None)
            for file in self._files:
                for _, line in self._lines_of(file):
                    if line and line.number is not None:
                        gaps.cover(line.number, line.number, line.at)
            gaps.low = 0
            report["absent"] = sum(last - first + 1
                for first, last, _ in gaps.gaps(self._starts, self._changes))
        return report

    def _check_file(self, file, report):
        contents = _Contents(file)
        problems = report["problems"]
        previous = None
        piece = b"\n"
        for piece in self._pieces(file):
            line = _read_piece(piece)
            contents.add(line, len(piece))
            if line is None:
                continue
            report["unknown"] += line.values is None
            if line.at is not None:
                if previous is not None and line.at < previous:
                    report["clock"].append((line.number, line.at))
                previous = line.at
            if _target_of(line) >= 0 and line.number not in self._changes:
                problems.append(("changes", f"{file}: a change is absent"))
        report["damaged"] += contents.damaged
        report["repeated"] += contents.repeated
        if contents.damaged:
            problems.append((str(file), f"damaged lines: {contents.damaged}"))
        if not piece.endswith(b"\n"):
            problems.append((str(file), "the last line is not complete"))
            report["incomplete"] = file == self._files[-1]
        if contents.size > self._file_size:
            problems.append((str(file), f"too large: {contents.size} bytes"))
        if contents.first is None:
            if file != self._files[-1]:
                problems.append((str(file), "no correct line"))
        elif file != self._files[-1]:
            if b"".join(self._pieces(f"{file}.index")) !=  \
                _index_lines(contents):
                problems.append(
                    (f"{file}.index", "absent, or not correct"))
            if self._closed.get(file) is None or  \
                _file_line(self._closed[file]) != _file_line(contents):
                problems.append(
                    ("summary", f"file {file} is absent, or not correct"))
        return contents

    def _check_names(self, report):
        """A file that was made and is not there now"""

        expected = 0
        for file in [*self._files, self._highest + 1]:
            if file > expected:
                name = str(expected) if file == expected + 1  \
                    else f"{expected} to {file - 1}"
                report["problems"].append(
                    (name, "absent, or it was never made"))
            expected = file + 1
        for name, is_correct in (
            ("summary", self._summary_ok), ("changes", self._changes_ok)):
            if not is_correct:
                report["problems"].append(
                    (name, "absent, or not correct"))

def _add_to_report(report, contents):
    report["size"] += contents.size
    report["lines"] += contents.lines
    _add_sources(report["sources"], contents.sources)

def _add_sources(total, sources):
    for source, (count, first_at, last_at) in sources.items():
        entry = total.get(source, (0, first_at, last_at))
        total[source] = (entry[0] + count,
            min(entry[1], first_at), max(entry[2], last_at))

def _record_of(line, position):
    """The Record of a line that has a source"""

    source = _source_of(line)
    if line.word == "mark":
        return Record(line.number, line.at, source, None, None, FLAG_ENDED,
            position)
    key = line.values[1] if len(line.values) == 3 else None
    flag = {"binary": FLAG_BINARY, "redact": FLAG_REDACTED}.get(line.word)
    return Record(line.number, line.at, source, key, line.values[-1], flag,
        position)

def _read_piece(piece):
    return read_line(piece[:-1]) if piece.endswith(b"\n") else None

def _target_of(line):
    """The number that an update line or a redact mark changes, or -1"""

    if line and line.values:
        if line.word == "update":
            return line.values[0]
        if line.word == "mark" and line.values[0] == "redact":
            return line.values[1]
    return -1

# --------------------------------------------------------------------------- #

class _View:
    """The records that read() selects, by number, and which numbers have a
    line.  Two files can have the same number after an error.  The record is
    the same, and the one in the first file is given"""

    def __init__(self, sources, count):
        self.sources = sources       # None: all
        self.count = count           # None: all
        self.low = None              # the first number that must have a line
        self.is_part = False         # the oldest file is not read completely
        self.records = {}
        self._usual = set()          # the numbers of records, with no marks
        self._ranges = []            # (first, last, AT or file)
        self._after = -1             # ignore this number, and those before it

    def start_after(self, number):
        self._after = number
        self.low = number + 1

    def cover(self, first, last, at):
        """These numbers have a line.  "at" is the time of the first one, or
        the file that starts with it"""

        ranges = self._ranges
        if ranges and first == ranges[-1][1] + 1:      # reads go forward
            ranges[-1] = (ranges[-1][0], last, ranges[-1][2])
        elif ranges and last == ranges[-1][0] - 1:     # or back
            ranges[-1] = (first, ranges[-1][1], at)
        else:
            ranges.append((first, last, at))

    def add(self, line, position):
        self.cover(line.number, line.number, line.at)
        record = self._record(line, position)
        if record and line.number > self._after:
            old = self.records.get(line.number)
            if old is None or old.position is None or  \
                position is not None and position < old.position:
                if old and old.flag == FLAG_REDACTED:  # one copy is enough
                    record = record._replace(flag=FLAG_REDACTED)
                self.records[line.number] = record
            elif record.flag == FLAG_REDACTED:
                self.records[line.number] = old._replace(flag=record.flag)
            if record.flag not in MARKS:
                self._usual.add(line.number)

    def _record(self, line, position):
        if line.values is None:
            return None
        if line.word == "mark" and line.values[0] == "abrupt":
            return Record(line.number, line.at, "*", None, None,
                FLAG_ABRUPT, position)
        source = _source_of(line)
        if source is None or  \
            self.sources is not None and source not in self.sources:
            return None
        return _record_of(line, position)

    def need(self):
        return None if self.count is None  \
            else max(0, self.count - len(self._usual))

    def is_enough(self):
        return self.count is not None and len(self._usual) >= self.count

    def first_number(self):
        return min(first for first, _, _ in self._ranges)

    def last_number(self):
        return max(last for _, last, _ in self._ranges)

    def gaps(self, starts, changes):
        """(FIRST, LAST, at) for the numbers that have no line.  "at" is for
        the line after them, as in cover().  The numbers between an abrupt
        start and the number before it were never records.  A number in
        "changes" is not a record"""

        result = []
        expected = self.low
        for first, last, at in sorted(self._ranges, key=lambda r: r[:2]):
            if expected is not None and first > expected:
                gaps = [(expected, first - 1)]
                for number, (_, previous) in starts.items():
                    gaps = _without(gaps, previous + 1, number - 1)
                for number in changes:
                    gaps = _without(gaps, number, number)
                result += [(*gap, at) for gap in gaps]
            expected = max(expected or 0, last + 1)
        return result

def _without(gaps, low, high):
    result = []
    for first, last in gaps:
        if last < low or first > high:
            result.append((first, last))
            continue
        if first < low:
            result.append((first, low - 1))
        if last > high:
            result.append((high + 1, last))
    return result

def _oldest(records, count):
    """The oldest "count" records, and the marks before the last of them"""

    if count is None:
        return records
    for index, record in enumerate(records):
        if record.flag not in MARKS:
            count -= 1
            if count == 0:
                return records[:index + 1]
    return records

def _newest(records, count):
    """The newest "count" records, and the marks after the oldest of them"""

    if count is None:
        return records
    for index in range(len(records) - 1, -1, -1):
        if records[index].flag not in MARKS:
            count -= 1
            if count == 0:
                return records[index:]
    return records

# --------------------------------------------------------------------------- #

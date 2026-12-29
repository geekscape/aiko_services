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
from collections import namedtuple
import errno
from datetime import datetime, timezone
import fcntl
import os
import re
import zlib

from aiko_services.main.context import Interface, context_args
from aiko_services.main.utilities.parser import generate_symbol, parse

__all__ = [
    "FLAG_BINARY", "FLAG_ENDED", "KINDS", "Line", "Record", "RecordStore",
    "RecordStoreFileImpl", "history_line", "mark_line", "read_line",
    "record_line", "record_store_args", "update_line"
]

KINDS = ("log", "history")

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
            data = text[usual.end():-1]
            if int(length) != len(data):
                return None
            values = [source, data]
        else:
            word, values = parse(f"{text})", dictionaries_flag=False)
            number, at = (values + [None, None])[:2]
            if not _is_number(number):
                number = -1                    # only in a word not known
            values = values[2:]
        return _read_values(word, int(number), at, values)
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
    if not correct or number < 0 or not isinstance(at, str) or  \
        not _RE_AT.fullmatch(at):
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
        for the kind "history" only.  The record waits for flush()"""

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

def record_store_args(storage):
    """init_args for composing a RecordStoreFileImpl"""

    return {**context_args(), "storage": storage}

# --------------------------------------------------------------------------- #

class Host:
    """The functions of the operating system that the store uses.  A test
    replaces them, to make an error or a power failure"""

    def now(self):
        """The arrival time: UTC, always with microseconds"""

        return datetime.now(tz=timezone.utc).isoformat(
            timespec="microseconds")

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

class RecordStoreFileImpl(RecordStore):
    """Records in files, which are entries of a Storage"""

    def __init__(self, context, storage, host=None):
        self._host = host if host else Host()
        self._sequences = {
            kind: _Sequence(kind, storage, self._host) for kind in KINDS}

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

class _Sequence:
    """The numbered files of one kind, which operate as one long file"""

    def __init__(self, kind, storage, host):
        self._kind = kind
        self._storage = storage
        self._host = host
        self._pending = []           # (number, line) that waits for flush()

        self._directory = os.path.join(os.getcwd(), kind)
        if not os.path.lexists(self._directory):
            storage.create(kind)
        if not os.path.lexists(self._path(0)):
            storage.add(f"{kind}/0")
        self._active = 0
        self._file = os.open(self._path(0), os.O_WRONLY | os.O_APPEND)
        lines = [line for _, line in self._scan(0) if line]
        self._next_number = lines[-1].number + 1 if lines else 0

    def _path(self, name):
        return os.path.realpath(os.path.join(self._directory, str(name)))

    def _scan(self, number):
        """(OFFSET, Line or None) for each line of one file.  Only the byte
        0a ends a line"""

        with open(self._path(number), "rb") as file:
            data = file.read()
        offset = 0
        for piece in data.split(b"\n"):
            if offset + len(piece) < len(data):
                yield offset, read_line(piece)
            elif piece:
                yield offset, None                # it has no new line
            offset += len(piece) + 1

    def add(self, source, payload, key):
        number = self._next_number
        at = self._host.now()
        if payload is None:
            line = mark_line(number, at, "ended", source)
        elif key is None:
            line = record_line(number, at, source, payload)
        else:
            line = history_line(number, at, source, key, payload)
        self._next_number += 1
        self._pending.append((number, line))
        return number

    def flush(self):
        if self._pending:
            data = b"".join(line for _, line in self._pending)
            self._host.write(self._file, data)
            self._host.flush(self._file)
            self._pending = []
        return True

    def close(self):
        result = self.flush()
        os.close(self._file)
        return result

    def list(self, sources, count, after):
        wanted = None if sources is None else set(sources)
        records = []
        lines = [((0, offset), line) for offset, line in self._scan(0)]
        lines += [(None, read_line(line[:-1])) for _, line in self._pending]
        for position, line in lines:
            if after is not None and position and position <= tuple(after):
                continue
            if line and line.values is not None:
                record = self._record(line, position)
                if record and (wanted is None or record.source in wanted):
                    records.append(record)
        return _newest(records, count) if after is None  \
            else _oldest(records, count)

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

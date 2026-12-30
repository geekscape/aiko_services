# Notes
# ~~~~~
# The records of a log view, with no screen: "aiko_recorder read" uses it, and
# the Log page of the Dashboard will (Recorder plan, section 4.4).
#
# A view subscribes to the live topics first, and then asks the Recorder for
# the earlier records.  A record that arrives between the two is in both.  It
# is removed from the live ones.  Two records are the same if their topic and
# complete text are equal, and they are counted: two equal records in the
# reply remove at most two live ones.
#
# Usage
# ~~~~~
#   model = LogModel()
#   model.live(live_record(topic, "text", at))    # [], until the reply
#   for record in model.earlier(records):         # the reply, and then the
#       print(log_line(record))                   #   live ones not in it
#   model.live(record)                            # [record]

from collections import Counter, namedtuple
import re

from aiko_services.main.record_store import FLAG_ABRUPT, FLAG_ABSENT, MARKS
from aiko_services.main.utilities.utc_iso8601 import (
    display_log_record, display_time
)

__all__ = [
    "LEVELS", "LogModel", "LogRecord", "is_level", "is_mark", "live_record",
    "log_line", "reply_record"
]

LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")

# "number" and "key" can be None.  "at" is the arrival time, in UTC
LogRecord = namedtuple("LogRecord", "kind source number at key text flag")

# The time of a log record is one field in UTC, and three in local time
_RE_LEVEL = re.compile(
    rf"\s*\d{{4}}-\d\d-\d\d\S*\s+(?:\S+\s+){{0,2}}?({'|'.join(LEVELS)})\s")

_RE_TIME = re.compile(r"\s*\d{4}-\d\d-\d\d[T _]\d\d:\d\d")

# --------------------------------------------------------------------------- #

def live_record(source, text, at, flag=None):
    return LogRecord("log", source, None, at, None, text, flag)

def reply_record(kind, item):
    """A LogRecord from the values of one record in a reply.  A ValueError if
    they are not correct"""

    size = 5 if kind == "history" else 4
    if not isinstance(item, list) or len(item) < size or  \
        not all(isinstance(value, str) for value in item[:size + 1]):
        raise ValueError(f"Incorrect record in a reply: {item!r:.300}")
    key = item[3] if kind == "history" else None
    flag = item[size] if len(item) > size else None
    return LogRecord(
        kind, item[0], int(item[1]), item[2], key, item[size - 1], flag)

def is_mark(record):
    return record.flag in MARKS

def is_level(record, level):
    """True if the record has this level, or a more serious one.  A record
    with no level, for example a traceback, is also True: to hide it could
    hide the fault"""

    found = _RE_LEVEL.match(record.text)
    return is_mark(record) or not found or  \
        LEVELS.index(found[1]) >= LEVELS.index(level)

def log_line(record, utc=False, number=False, source=True):
    """The record for a person to read.  Its time is the one in its text, if
    there is one, and else its arrival time.  A control character in the text
    could change the terminal, so it is shown as an escape"""

    at = display_time(record.at, utc, milliseconds=True)
    if record.flag == FLAG_ABSENT:
        text = f"{at} -- records absent: {record.text} --"
    elif is_mark(record):
        text = f"{at} -- {record.text} --"
    elif record.kind == "history":
        text = f"{at} {record.key} {record.text}"
    elif record.flag or not _RE_TIME.match(record.text):
        text = f"{at} {record.text}"
    else:
        text = display_log_record(record.text, utc)
    if record.flag and not is_mark(record):
        text += f" ({record.flag})"
    fields = []
    if number:
        fields.append("-" if record.number is None else str(record.number))
    if source and record.flag not in (FLAG_ABRUPT, FLAG_ABSENT):
        fields.append(record.source)
    return _printable(" ".join([*fields, text]))

def _printable(text):
    return "".join(character
        if character.isprintable() or character in "\n\t"
        else character.encode("unicode_escape").decode("ascii")
        for character in text)

# --------------------------------------------------------------------------- #

class LogModel:
    """Merges the earlier records with the live ones"""

    def __init__(self):
        self._waiting = []           # live records, until the reply arrives

    def live(self, record):
        """The records to show now"""

        if self._waiting is None:
            return [record]
        self._waiting.append(record)
        return []

    def earlier(self, records):
        """The records of the reply, and then the live ones that waited"""

        waiting, self._waiting = self._waiting or [], None
        counts = Counter((record.source, record.text) for record in records
                         if not is_mark(record))
        result = list(records)
        for record in waiting:
            key = record.source, record.text
            if counts[key]:
                counts[key] -= 1
            else:
                result.append(record)
        return result

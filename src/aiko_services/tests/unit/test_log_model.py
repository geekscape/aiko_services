# Aiko Services tests: the records of a log view
# ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
# The merge of the earlier records with the live ones, and the text that a
# person reads.  No screen and no MQTT server is necessary.
#
# Usage
# ~~~~~
# pytest src/aiko_services/tests/unit/test_log_model.py

import pytest

from aiko_services.main.log_model import (
    LogModel, LogRecord, is_level, live_record, log_line, reply_record
)

A, B = "aikotest/host/1/0/log", "aikotest/host/2/0/log"
AT = "2026-12-29T03:15:07.123456+00:00"

def live(text, source=A):
    return live_record(source, text, AT)

def earlier(*texts, source=A):
    return [reply_record("log", [source, str(number), AT, text])
            for number, text in enumerate(texts)]

def texts(records):
    return [record.text for record in records]

def test_the_live_records_are_after_the_earlier_ones():
    model = LogModel()
    assert model.live(live("three")) == model.live(live("four")) == []

    assert texts(model.earlier(earlier("one", "two"))) ==  \
        ["one", "two", "three", "four"]

    assert texts(model.live(live("two"))) == ["two"]     # a new record

def test_a_record_in_both_is_shown_one_time():
    model = LogModel()
    model.live(live("two"))
    model.live(live("three"))
    assert texts(model.earlier(earlier("one", "two"))) ==  \
        ["one", "two", "three"]

def test_duplicates_are_counted():
    model = LogModel()
    for _ in range(3):
        model.live(live("same"))
    assert texts(model.earlier(earlier("same", "same"))) == ["same"] * 3

def test_the_source_is_a_part_of_a_record():
    model = LogModel()
    model.live(live("same", B))
    assert [record.source for record in model.earlier(earlier("same"))] ==  \
        [A, B]

def test_a_mark_is_not_a_duplicate():
    model = LogModel()
    model.live(live("process ended"))
    mark = reply_record("log", [A, "1", AT, "process ended", "ended"])
    assert len(model.earlier([mark])) == 2

def test_the_values_of_a_reply():
    assert reply_record("log", [A, "7", AT, "text"]) ==  \
        LogRecord("log", A, 7, AT, None, "text", None)
    assert reply_record("history", ["registrar", "7", AT, "k", "v",
        "updated"]) ==  \
        LogRecord("history", "registrar", 7, AT, "k", "v", "updated")

@pytest.mark.parametrize("item", [
    "text", [], [A, "7", AT], [A, "x", AT, "text"], [A, "7", AT, ["a"]],
    [A, "7", AT, "text", ["flag"]]])
def test_a_reply_that_is_not_correct(item):
    with pytest.raises(ValueError):
        reply_record("log", item)

@pytest.mark.parametrize("text, expected", [
    (f"{AT} WARNING  CAMERA text", True),
    (f"{AT}    ERROR  CAMERA text", True),
    (f"{AT}     INFO  CAMERA an ERROR text", False),
    (f"{AT}    DEBUG  CAMERA text", False),
    ("2026-12-29_04:35:22.897 INFO  CAMERA text", False),
    ("2026-12-29 04:35:22.897 AEDT  INFO CAMERA text", False),
    ("Traceback (most recent call last):", True), ("", True)])
def test_the_level_of_a_record(text, expected):
    """A record with no level is shown: it can be a part of a fault"""

    assert is_level(live(text), "WARNING") is expected

@pytest.mark.parametrize("record, expected", [
    (live(f"{AT} INFO  CAMERA text"), f"{A} {AT} INFO  CAMERA text"),
    (live("no time"), f"{A} {AT} no time"),
    (reply_record("log", [A, "7", AT, "AP9B", "binary"]),
        f"{A} {AT} AP9B (binary)"),
    (reply_record("log", [A, "7", AT, "process ended", "ended"]),
        f"{A} {AT} -- process ended --"),
    (reply_record("log", ["*", "7", AT, "abrupt stop", "abrupt"]),
        f"{AT} -- abrupt stop --"),
    (reply_record("log", ["*", "7", AT, "3", "absent"]),
        f"{AT} -- records absent: 3 --"),
    (reply_record("history", ["registrar", "7", AT, "k", "v"]),
        f"registrar {AT} k v")])
def test_the_line_of_a_record(record, expected):
    assert log_line(record, utc=True) == expected

def test_the_parts_of_a_line():
    record, = earlier("no time")
    assert log_line(record, utc=True, source=False) == f"{AT} no time"
    assert log_line(record, utc=True, number=True) == f"0 {A} {AT} no time"
    assert log_line(live("x"), utc=True, number=True).startswith("- ")
    assert AT not in log_line(live(f"{AT} INFO  A text"))        # local time

def test_a_control_character_does_not_reach_the_terminal():
    line = log_line(live("a\x1b[2Jb\r\x07\x9b1mc\n\té 日本"), utc=True)
    assert line.endswith("a\\x1b[2Jb\\r\\x07\\x9b1mc\n\té 日本")

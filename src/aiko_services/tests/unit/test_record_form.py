# Usage
# ~~~~~
# pytest [-s] unit/test_record_form.py
#
# The lines of the store of the Recorder.  The examples are read from
# documentation/design/recorder/record_form.md, which is the contract.

from pathlib import Path
import random
import re
import zlib

import pytest

from aiko_services.main.record_store import (
    history_line, mark_line, read_line, record_line, update_line
)
from aiko_services.main.utilities.parser import parse

AT = "2026-12-29T03:15:07.123456+00:00"
SOURCE = "aiko/robbie/1201/0/log"
FORM = "documentation/design/recorder/record_form.md"

def examples():
    for directory in Path(__file__).resolve().parents:
        if (directory / FORM).is_file():
            text = (directory / FORM).read_text(encoding="utf-8")
            return [line for line in text.splitlines()
                    if re.fullmatch(r"\(\w+ .* [0-9a-f]{8}\)", line)]
    return []                        # an installed package has no documents

def write(line):
    """Write a Line again, from its values"""

    word, number, at, values = line
    if word in ("record", "binary"):
        return record_line(number, at, *values)
    if word == "history":
        return history_line(number, at, *values)
    if word == "update":
        return update_line(number, at, *values)
    return mark_line(number, at, *values)

def test_each_example_is_correct():
    lines = examples()
    if not lines:
        pytest.skip("The record form document is not available")
    words = set()
    for text in lines:
        data = text.encode()
        assert data[-9:-1] == b"%08x" % zlib.crc32(data[:-9]), text
        line = read_line(data)
        words.add(line.word)
        if line.values is not None and line.word != "redact":
            assert write(line) == data + b"\n", text
    assert {"record", "binary", "history", "update", "mark", "redact",
            "store", "index", "source", "other", "file", "start"} <= words

def test_the_text_of_the_examples():
    """What section 1.5 of the record form says about its lines"""

    values = {line.number: line.values for line in
        (read_line(text.encode()) for text in examples())
        if line.word in ("record", "binary") and
           line.values[0] == SOURCE}
    if not values:
        pytest.skip("The record form document is not available")
    assert values[18][1] == "File \"x\\y.py\"\nKeyError: 'a'"
    assert values[19][1] == ""
    assert values[20][1] == "clé: 42"
    assert values[21][1] == b"\x00\xffA"
    assert values[27][1] == "C:\\new\\table"

DIFFICULT = [
    "", " ", "\n", "\r", "\r\n", "\\", "\\n", "\\\\n", "C:\\new\\table",
    "a\u2028b\u2029c\x85d\x0be\x0cf", "'q'", '"', "(", ")", "(a: 1)", "12:30",
    "key:", "0:", "\x00", "\u0663:", "clé", "\U0001f916", "tab\there"
]

@pytest.mark.parametrize("text", DIFFICULT)
def test_difficult_text_is_the_same_after_a_write_and_a_read(text):
    for data, values in (
        (record_line(7, AT, SOURCE, text), [SOURCE, text]),
        (history_line(7, AT, "registrar", "a key", text),
            ["registrar", "a key", text]),
        (update_line(7, AT, 3, text), [3, text])):
        assert data.count(b"\n") == 1 and data.endswith(b"\n")
        line = read_line(data[:-1])
        assert (line.number, line.at, line.values) == (7, AT, values)

def test_random_text_and_sources():
    source = random.Random(22)
    pieces = DIFFICULT + ["a", "aiko/x/1/0/log", "0", ":"]
    for number in range(50_000):
        text = "".join(source.choices(pieces, k=source.randint(0, 6)))
        name = "".join(source.choices(pieces, k=2)).replace("\n", "") or "x"
        data = record_line(number, AT, name, text)
        assert read_line(data[:-1]).values == [name, text]

def test_bytes_are_the_same_after_a_write_and_a_read():
    for payload in (b"", b"\n", b"\xff\x00", bytes(range(256))):
        line = read_line(record_line(1, AT, SOURCE, payload)[:-1])
        assert (line.word, line.values) == ("binary", [SOURCE, payload])

def test_the_usual_form_and_parse_give_the_same():
    """The regular expression of read_line() is only faster"""

    for text in DIFFICULT:
        data = record_line(7, AT, SOURCE, text)
        word, values = parse(data[:-1].decode(), dictionaries_flag=False)
        escaped = text.replace("\\", "\\\\").replace("\n", "\\n")
        assert (word, values[:-1]) == ("record", ["7", AT, SOURCE, escaped])

def test_a_line_that_is_not_correct_is_damaged():
    data = record_line(7, AT, SOURCE, "Frame rate 29.9")[:-1]
    for index in range(len(data)):
        for bit in (1, 32, 128):
            changed = bytearray(data)
            changed[index] ^= bit
            assert read_line(bytes(changed)) is None
        assert read_line(data[:index]) is None
    assert read_line(b"") is None

def close(text):
    data = f"{text} ".encode()
    return b"%b%08x)" % (data, zlib.crc32(data))

@pytest.mark.parametrize("text", [
    f"(record 7 {AT} {SOURCE}",                      # a value is absent
    f"(record -7 {AT} {SOURCE} 1:a", f"(record 07 {AT} {SOURCE} 1:a",
    f"(record 7 2026-12-29 {SOURCE} 1:a", f"(record 7 {AT} {SOURCE} 9:a",
    f"(record 7 {AT} {SOURCE} (a b)", f"(record 7 {AT} {SOURCE} 0: x",
    f"(binary 7 {AT} {SOURCE} 3:a*b", f"(update 7 {AT} x 1:a",
    f"(mark 7 {AT} redact x ()", f"(mark 7 {AT} redact 3 (4)",
    f"(mark 7 {AT} ended", f"(mark 7 {AT} stop now", "(record 7 (",
    f"(mark 7 {AT} abrupt", f"(mark 7 {AT} abrupt 7",
    f"(mark 7 {AT} abrupt -1", f"(mark 7 {AT} abrupt 06",
    f"(mark 7 {AT} abrupt None", f"(mark 7 {AT} abrupt (6)",
    "(" * 5000])
def test_a_correct_checksum_with_wrong_values_is_damaged(text):
    assert read_line(close(text)) is None

def test_a_word_that_is_not_known_is_not_damage():
    line = read_line(close(f"(roll_up 7 {AT} a (b c)"))
    assert (line.word, line.number, line.values) == ("roll_up", 7, None)
    line = read_line(close(f"(mark 8 {AT} moved x"))
    assert (line.word, line.number, line.values) == ("mark", 8, None)

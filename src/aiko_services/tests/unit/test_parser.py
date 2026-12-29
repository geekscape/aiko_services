# Usage
# ~~~~~
# pytest [-s] unit/test_parser.py
#
# Unit tests for the S-expression parser (main/utilities/parser.py): what
# generate() writes, parse() reads back unchanged, and a payload that is not
# well formed raises ValueError, never another exception.

import random
import time

import pytest

from aiko_services.main.utilities.parser import (
    generate, generate_symbol, parse
)
from aiko_services.tests.unit import parser_reference

@pytest.mark.parametrize("argument", [
    "8080:127.0.0.1:8080",          # digits and a colon: a length prefix
    "localhost:8080:127.0.0.1:8080",
    "12:30",
    "two words",
    "(parenthesis)",
    "plain",
])
def test_generate_then_parse_round_trips_an_argument(argument):
    payload = generate("response", ["000003", "7216", "ssh", "-L", argument])
    command, arguments = parse(payload)
    assert command == "response"
    assert arguments == ["000003", "7216", "ssh", "-L", argument]

def test_a_length_prefix_longer_than_the_payload_is_a_value_error():
    """The ProcessManager published this before its reply used generate()"""

    with pytest.raises(ValueError, match="Length prefix"):
        parse("(response 000003 7216 ssh -L 8080:127.0.0.1:8080 devops@host)")

def test_an_unquoted_time_is_a_value_error():
    with pytest.raises(ValueError):
        parse("(log 12:30 lunch)")

def test_a_list_without_its_closing_parenthesis_is_a_value_error():
    with pytest.raises(ValueError, match="closing"):
        parse("(text 0 0 hello")
    with pytest.raises(ValueError, match="closing"):
        parse("(a (b c) (d e)")

def test_well_formed_payloads_are_unchanged():
    assert parse("(text 0 0 hello)") == ("text", ["0", "0", "hello"])
    assert parse('(text 0 0 "12:30")') == ("text", ["0", "0", "12:30"])
    assert parse("(a (b c) d)") == ("a", [["b", "c"], "d"])
    assert parse("(list topic 0:)") == ("list", ["topic", None])
    assert parse("(item 5:a b c)") == ("item", ["a b c"])

# The pieces that select each path of parse(), and those next to each path:
# a digit that is not ASCII, white space that does not divide symbols, and a
# length that is correct, too long, zero or at the end of the payload

PIECES = [
    "(", "(", "(", ")", ")", ")", " ", " ", " ", " ", "\t", "\n", "\r",
    "\u2028", "'", '"', ":", "0:", "1:", "2:", "3:", "12:", "007:", "\u0663:",
    "0", "7", "a", "b", "key:", "k: v", '""', "''", "'q'", '"a b"', "5:a b c",
    "\\", "\\n", "\u00e9", "\U0001f916", "(a b)", "(a: 1 b: 2)", "()"
]

def outcome(function, *arguments, **keywords):
    try:
        return function(*arguments, **keywords)
    except Exception as exception:
        return type(exception)

def random_payload(source):
    text = "".join(source.choices(PIECES, k=source.randint(0, 12)))
    return f"({text})" if source.random() < 0.7 else text

def test_the_same_result_as_before():
    source = random.Random(20261230)
    errors = 0
    for _ in range(1_000_000):
        payload = random_payload(source)
        expected = outcome(parser_reference.parse, payload)
        assert outcome(parse, payload) == expected, repr(payload)
        errors += isinstance(expected, type)
    assert 100_000 < errors < 900_000  # both paths really occurred

@pytest.mark.parametrize("flags", [
    {"car_cdr": False}, {"dictionaries_flag": False},
    {"car_cdr": False, "dictionaries_flag": False}])
def test_the_same_result_as_before_with_each_flag(flags):
    source = random.Random(1)
    for _ in range(50_000):
        payload = random_payload(source)
        assert outcome(parse, payload, **flags) ==  \
            outcome(parser_reference.parse, payload, **flags), repr(payload)

def random_value(source, depth=0):
    kind = source.random()
    if depth < 3 and kind < 0.15:
        return [random_value(source, depth + 1)
                for _ in range(source.randint(0, 4))]
    if depth < 3 and kind < 0.25:
        return {f"k{index}": random_value(source, depth + 1)
                for index in range(source.randint(0, 3))}
    if kind < 0.35:
        return source.choice([None, 0, 1.5, True, (), ("a", "b c")])
    return "".join(source.choices(PIECES, k=source.randint(0, 3)))

def starts_with_a_quote(value):
    if isinstance(value, dict):
        value = [*value.keys(), *value.values()]
    if isinstance(value, (list, tuple)):
        return any(starts_with_a_quote(element) for element in value)
    return isinstance(value, str) and value[:1] in ("'", '"')

def test_generate_gives_the_same_text_as_before():
    """The one difference is a text that starts with a quote"""

    source = random.Random(2)
    same = different = 0
    for _ in range(200_000):
        values = [random_value(source) for _ in range(source.randint(0, 4))]
        if starts_with_a_quote(values):
            different += 1
            continue
        same += 1
        assert generate("command", values) ==  \
            parser_reference.generate("command", values), repr(values)
    assert same > 50_000 and different > 10_000

@pytest.mark.parametrize("text", [
    "'q'", '"q"', "'", '"', "''", '""', "'q", '"a" b', "'a' 'b'", "'(' x"])
def test_text_that_starts_with_a_quote(text):
    payload = generate("command", [text, "next", {"key": text}, [text]])
    expected = ("command", [text, "next", {"key": text}, [text]])
    assert parse(payload) == expected
    assert generate_symbol(text) == f"{len(text)}:{text}"
    assert parser_reference.parse(payload) == expected  # an older receiver

def test_a_quote_that_is_not_first_needs_no_length():
    assert generate("command", ["it's"]) == "(command it's)"
    assert parse("(command it's)") == ("command", ["it's"])

def test_a_large_message_is_not_slow():
    """The time is proportional to the size.  Before, it was to its square"""

    def fastest(size):
        payload = "(command " + "(item 5:a b c value) " * (size // 21) + ")"
        times = []
        for _ in range(5):
            start = time.perf_counter()
            parse(payload)
            times.append(time.perf_counter() - start)
        return min(times)
    assert fastest(65_536) < 40 * fastest(4_096)

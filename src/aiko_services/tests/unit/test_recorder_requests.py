# Aiko Services tests: requests to the Recorder, and its replies
# ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
# The functions "read" and "list".  The contract is in
# documentation/concepts/recorder.md, "Specification".  A request goes in as
# the text of a message, and the reply goes through the reader of
# main/response.py.  No MQTT server is necessary.
#
# Usage
# ~~~~~
# pytest src/aiko_services/tests/unit/test_recorder_requests.py

from datetime import datetime, timedelta, timezone
import os

import pytest

import aiko_services as aiko
from aiko_services.main import recorder as recorder_module
from aiko_services.main.response import ResponseReader
from aiko_services.main.utilities import generate, parse
from aiko_services.tests.unit.test_recorder_restore import (
    A, B, deliver, disk, host, start
)

HOST_2 = "aikotest/host_2/1/0/log"

@pytest.fixture
def ask(monkeypatch):
    """ask(actor, function, ...) gives the messages and the Response"""

    messages = []

    class Message:
        subscribe = unsubscribe = lambda self, topic: None

        def publish(self, topic, payload):
            if topic != aiko.aiko.topic_log:         # a warning is not here
                messages.append((topic, payload))
    monkeypatch.setattr(aiko.aiko, "message", Message())
    monkeypatch.setattr(aiko.process.connection, "is_connected",
        lambda state: state == aiko.ConnectionState.TRANSPORT)

    def request(actor, function, *arguments, topic_response=None):
        messages.clear()
        replies = []
        reader = ResponseReader(replies.append, timeout=60)
        topic = topic_response or reader.topic_response
        name, parameters = parse(generate(function, [topic, *arguments]))
        assert actor.deny_function(name, parameters) is None
        getattr(actor, name)(*parameters)
        assert {name for name, _ in messages} <= {topic}
        reader._is_running = True
        payloads = [payload for _, payload in messages]
        for payload in payloads:
            reader._message_handler(None, topic, payload)
        reader.stop()
        return payloads, replies[0] if replies else None
    return request

@pytest.fixture
def clock(host, monkeypatch):
    clock = {"time": datetime(2026, 12, 29, 3, 0, tzinfo=timezone.utc)}
    host.now = lambda: clock["time"].isoformat(timespec="microseconds")
    monkeypatch.setattr(recorder_module, "_time_now", lambda: clock["time"])
    clock["add"] = lambda seconds: clock.update(
        time=clock["time"] + timedelta(seconds=seconds))
    return clock

def texts(response):
    assert response.is_complete
    return [item[3] for item in response.items]

# read --------------------------------------------------------------------- #

def test_read_with_each_limit(start, ask, clock):
    """COUNT, DURATION, and both: the smaller result applies"""

    actor = start()
    for index in range(10):                          # one record each 10 s
        deliver(actor, A, f"text {index}")
        clock["add"](10)
    everything = [f"text {index}" for index in range(10)]

    for count, duration, expected in (
        ("*", "*", 10), (3, "*", 3), (99, "*", 10), ("*", 35, 3),
        ("*", "1", 0), (2, 35, 2), (9, 35, 3), ("*", 10 ** 30, 10)):
        _, response = ask(actor, "read", "log", ["*"], count, duration)
        assert texts(response) == everything[10 - expected:],  \
            (count, duration)

    _, response = ask(actor, "read", "log", ["*"], 1, "*")
    assert response.items ==  \
        [[A, "9", "2026-12-29T03:01:30.000000+00:00", "text 9"]]

def test_reply_limit_changes_while_it_operates(start, ask):
    actor = start(reply_limit=5)
    deliver(actor, A, *map(str, range(20)))
    assert actor.share["reply_limit"] == 5
    assert texts(ask(actor, "read", "log", ["*"], "*", "*")[1]) ==  \
        ["15", "16", "17", "18", "19"]

    actor._ec_producer_change_handler("update", "reply_limit", "7")
    assert len(ask(actor, "read", "log", ["*"], 9, "*")[1].items) == 7
    assert len(ask(actor, "read", "log", ["*"], 3, "*")[1].items) == 3

    actor._ec_producer_change_handler("update", "reply_limit", "0")
    actor._ec_producer_change_handler("update", "reply_limit", "65537")
    assert actor.share["reply_limit"] == 7
    assert len(ask(actor, "read", "log", ["*"], "*", "*")[1].items) == 7

def test_reply_limit_includes_the_marks(start, ask):
    actor = start(reply_limit=5)
    for index in range(20):
        deliver(actor, f"aikotest/host/1/s{index}/log", "text")
    deliver(actor, "aikotest/host/1/0/state", "(absent)")
    items = ask(actor, "read", "log", ["*"], 1, "*")[1].items
    assert [item[0] for item in items] ==  \
        [f"aikotest/host/1/s{index}/log" for index in range(15, 20)]

def test_a_filter_with_wildcards(start, ask):
    actor = start()
    for topic in (A, B, HOST_2):
        deliver(actor, topic, topic)

    for sources, expected in (
        ([A], [A]), ([A, HOST_2], [A, HOST_2]),
        (["aikotest/host/+/+/log"], [A, B]),
        (["aikotest/+/1/0/log"], [A, HOST_2]),
        (["aikotest/host_2/#", B], [B, HOST_2]), (["#"], [A, B, HOST_2]),
        (["aikotest/+/log"], []), (["aikotest/absent/1/0/log"], [])):
        _, response = ask(actor, "read", "log", sources, "*", "*")
        assert texts(response) == expected, sources

def test_records_that_wait_are_in_the_reply(start, ask):
    actor = start()
    deliver(actor, A, "one")
    actor._write_timer()
    deliver(actor, A, "two", "three")
    assert actor._store.waiting() == 2

    assert texts(ask(actor, "read", "log", [A], "*", "*")[1]) ==  \
        ["one", "two", "three"]
    _, response = ask(actor, "list", "log", ["*"])
    assert response.items[0][:2] == [A, "3"]

def test_each_flag(start, ask):
    actor = start()
    deliver(actor, A, "text", b"\x00\xffA")
    actor._store.add("log", A, None)
    actor._write_timer()
    os.close(actor._store_lock)                      # with no stop mark
    actor._store = None
    actor = start()

    _, response = ask(actor, "read", "log", ["*"], "*", "*")

    assert [(item[0], *item[3:]) for item in response.items] == [
        (A, "text"), (A, "AP9B", "binary"), (A, "process ended", "ended"),
        ("*", "abrupt stop", "abrupt")]

def test_read_the_kind_history(start, ask):
    """The kind has records from E5, and each reader is ready"""

    actor = start()
    actor._store.add("history", "registrar", "(add a)", key="a@t")
    _, response = ask(actor, "read", "history", ["registrar"], "*", "*")
    assert [item[:2] + item[3:] for item in response.items] ==  \
        [["registrar", "0", "a@t", "(add a)"]]
    assert ask(actor, "read", "log", ["*"], "*", "*")[0] == ["(item_count 0)"]

# list --------------------------------------------------------------------- #

def test_list_the_sources(start, ask, clock):
    actor = start()
    deliver(actor, B, "one")
    clock["add"](60)
    deliver(actor, A, "two", "three")
    deliver(actor, HOST_2, "four")
    first, last = ("2026-12-29T03:00:00.000000+00:00",
                   "2026-12-29T03:01:00.000000+00:00")

    _, response = ask(actor, "list", "log", ["*"])
    assert response.items == [
        [A, "2", last, last], [B, "1", first, first],
        [HOST_2, "1", last, last]]
    _, response = ask(actor, "list", "log", ["aikotest/host/+/+/log"])
    assert [item[0] for item in response.items] == [A, B]

    actor._ec_producer_change_handler("update", "reply_limit", "2")
    _, response = ask(actor, "list", "log", ["*"])   # the newest ones
    assert [item[0] for item in response.items] == [A, HOST_2]

def test_list_has_the_sources_of_each_file(start, ask):
    actor = start()
    sequence = actor._store._sequences["log"]
    for index in range(4):
        deliver(actor, A if index % 2 else B, "text")
        actor._write_timer()
        sequence._close_file()
    deliver(actor, A, "text")
    for _ in range(2):                               # the total is in memory
        _, response = ask(actor, "list", "log", ["*"])
        assert [item[:2] for item in response.items] == [[A, "3"], [B, "2"]]
    actor.close_store()
    actor = start()
    assert [item[:2] for item in
        ask(actor, "list", "log", ["*"])[1].items] == [[A, "3"], [B, "2"]]

# Refused ------------------------------------------------------------------ #

LOG = ("log", ["*"])
REASONS = {
    "kind": ("read", "metrics", ["*"], "*", "*"),
    "kind of list": ("list", "metrics", ["*"]),
    "kind is a list": ("read", ["log"], ["*"], "*", "*"),
    "no source": ("read", "log", [], "*", "*"),
    "too many sources": ("list", "log", [A] * 65),
    "sources are not a list": ("read", "log", A, "*", "*"),
    "a source is a list": ("read", "log", [[A]], "*", "*"),
    "a source is empty": ("read", "log", [""], "*", "*"),
    "a source is too long": ("read", "log", ["x" * 257], "*", "*"),
    "a source is not a filter": ("read", "log", ["a/#/b"], "*", "*"),
    "a source has a control character": ("list", "log", ["a\x01b"]),
    "count is 0": ("read", *LOG, 0, "*"),
    "count is negative": ("read", *LOG, "-1", "*"),
    "count is too large": ("read", *LOG, 65_537, "*"),
    "count is not a number": ("read", *LOG, "x", "*"),
    "count is a list": ("read", *LOG, ["1"], "*"),
    "duration is too small": ("read", *LOG, "*", "0.5"),
    "duration is not a number": ("read", *LOG, "*", "nan"),
    "duration is infinite": ("read", *LOG, "*", "inf"),
}

@pytest.mark.parametrize("reason", REASONS)
def test_a_refused_request_gets_item_count_0(
    start, ask, monkeypatch, reason):

    actor = start()
    deliver(actor, A, "text")
    warnings = []
    monkeypatch.setattr(actor.logger, "warning", warnings.append)

    payloads, _ = ask(actor, *REASONS[reason])

    assert payloads == ["(item_count 0)"]
    assert len(warnings) == 1 and "refused" in warnings[0]

@pytest.mark.parametrize("state", ["none", "stopped", "fault"])
@pytest.mark.parametrize("function", ["read", "list"])
def test_a_request_is_refused_in_a_state(
    start, ask, host, monkeypatch, state, function):

    actor = start(store=state != "none")
    deliver(actor, A, "one")
    if state == "stopped":
        actor._ec_producer_change_handler("update", "storage_free", "99")
    if state == "fault":
        host.fail.add("write")
        deliver(actor, A, "two")
        actor._write_timer()
    assert actor.share["storage"]["state"] == state
    warnings = []
    monkeypatch.setattr(actor.logger, "warning", warnings.append)

    arguments = ("*", "*") if function == "read" else ()
    payloads, _ = ask(actor, function, *LOG, *arguments)

    assert payloads == ["(item_count 0)"]
    assert len(warnings) == 1 and state in warnings[0]

@pytest.mark.parametrize("topic", ["aikotest/a/1/0/log", "a", "aikotest/#"])
def test_a_response_topic_that_is_not_correct_gets_no_reply(
    start, ask, topic):

    actor = start()
    payloads, _ = ask(actor, "list", *LOG, topic_response=topic)
    assert payloads == []

def test_refused_requests_have_a_limited_rate_of_warnings(
    start, ask, monkeypatch):
    """The Recorder records its own log"""

    actor = start()
    warnings = []
    monkeypatch.setattr(actor.logger, "warning", warnings.append)
    for index in range(50):
        ask(actor, "list", f"kind_{index}", ["*"])
    assert len(warnings) == 1
    assert len(actor._reports) < 5

# T3.7: the form of a reply ------------------------------------------------ #

TEXTS = ["ends with a colon:", ":", "8:text", 'say "x"', "'x'", '"', "", " ",
    "one\ntwo\n", "\r\n", "(a (b) c", ")", "a\tb", "a: b", "\u00a0", "é 日本 🙂",
    "[redacted]", "\\n", "\u2028", "0:", '""', "a\x00b"]

def test_difficult_text_in_a_reply(start, ask):
    actor = start()
    deliver(actor, A, *TEXTS)

    payloads, response = ask(actor, "read", "log", ["*"], "*", "*")

    assert texts(response) == TEXTS
    assert all(len(item) == 4 for item in response.items)
    assert len(payloads) == 2

def test_64_records_in_each_message(start, ask):
    actor = start()
    deliver(actor, A, *map(str, range(130)))

    payloads, response = ask(actor, "read", "log", ["*"], "*", "*")

    assert payloads[0] == "(item_count 3)"
    assert [len(parse(payload)[1]) for payload in payloads[1:]] == [64, 64, 2]
    assert texts(response) == [str(number) for number in range(130)]

def test_one_large_record_is_one_message(start, ask):
    actor = start()
    large = "x" * 100_000
    deliver(actor, A, "one", large, "two", "y" * 40_000, "z" * 40_000)

    payloads, response = ask(actor, "read", "log", ["*"], "*", "*")

    assert payloads[0] == "(item_count 4)"
    counts = [len(parse(payload)[1]) for payload in payloads[1:]]
    assert counts == [1, 1, 2, 1]
    assert all(len(payload) <= 65_536 for payload, count in
               zip(payloads[1:], counts) if count > 1)
    assert texts(response) ==  \
        ["one", large, "two", "y" * 40_000, "z" * 40_000]

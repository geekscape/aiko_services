#!/usr/bin/env python3
#
# Aiko Services tests: the Recorder
# ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
# The Recorder had no tests at all.  These are the first, and they need no
# message broker: the handler takes a topic and a payload, and publishes
# through an ECProducer, so a double records what it published.
#
# What they hold, which is what the Recorder got wrong:
#
# - an evicted topic must lose its shared state, or a consumer keeps that
#   topic's last log record for ever
# - both sizes are a client's to change, and a bad value must leave the
#   one in force alone and say so
# - the counters are the Recorder's own, because a share item is writable
#   from the "control" topic and arithmetic on one then fails
#
# To Do
# ~~~~~
# - The whole ring buffer in the shared state, once that is settled

from collections import deque
from types import SimpleNamespace

import pytest

import aiko_services as aiko
from aiko_services.main.process import ProcessImplementation
from aiko_services.main.recorder import (
    LRU_CACHE_SIZE, RING_BUFFER_SIZE, RecorderImpl, SERVICE_TYPE,
)
from aiko_services.main.utilities import LRUCache, generate, parse

TOPIC = "aiko/host/1234/1/log"
OTHER = "aiko/host/5678/1/log"

class FakeECProducer:
    """Records what the Recorder published, instead of a broker"""

    def __init__(self, share):
        self.share = share
        self.updates, self.removes = [], []

    def add_handler(self, handler):
        self.handler = handler

    def get(self, item_name):
        item = self.share
        for key in item_name.split("."):
            item = item.get(key) if isinstance(item, dict) else None
        return item

    def update(self, item_name, item_value):
        self.updates.append((item_name, item_value))
        path = item_name.split(".")
        target = self.share
        for key in path[:-1]:
            target = target.setdefault(key, {})
        target[path[-1]] = item_value

    def remove(self, item_name):
        self.removes.append(item_name)
        path = item_name.split(".")
        target = self.share
        for key in path[:-1]:
            target = target.get(key, {})
        target.pop(path[-1], None)

@pytest.fixture
def recorder():
    """A composed Recorder whose publications are collected.  The Service
    registers, which needs no broker, and nothing subscribes"""

    def make(lru_cache_size=4, ring_buffer_size=3):
        actor = aiko.compose_instance(RecorderImpl, {
            **aiko.service_args(SERVICE_TYPE, protocol="r:0"),
            "topic_path_filter": f"{TOPIC}",
            "lru_cache_size": lru_cache_size,
            "ring_buffer_size": ring_buffer_size})
        actor.ec_producer = FakeECProducer(actor.share)
        return actor
    return make

def deliver(actor, topic, text):
    actor.recorder_handler(None, topic, text)

# A log record is stored as it arrived ----------------------------------- #
#
# It used to have its parentheses turned into braces, and a replace() that
# was meant to remove a non-breaking space but had an ordinary space on
# both sides, so it did nothing.  Neither is necessary, and the first made
# the Recorder report a log record that nobody wrote.  These tests hold
# the parser contract that makes the substitutions unnecessary.

AWKWARD = [
    "INFO call (a b) done", "(unbalanced", "unbalanced)", "(",
    "a (b (c) d) e", 'say "hello"', "line one\nline two", "a\tb", "",
    "12:30:45 INFO", "a\u00a0b", "\u00a0",
]

@pytest.mark.parametrize("record_text", AWKWARD,
    ids=[repr(text) for text in AWKWARD])
def test_the_parser_carries_an_awkward_log_record(record_text):
    """generate() gives a value with a space, a parenthesis, a quote, a
    newline or a non-breaking space a length prefix, and parse() returns
    it exactly.  So the Recorder needs no substitution of its own"""

    payload = generate("update", ["lru_cache.t", record_text])

    assert parse(payload)[1][1] == record_text

@pytest.mark.parametrize("record_text", AWKWARD,
    ids=[repr(text) for text in AWKWARD])
def test_an_awkward_record_is_stored_as_it_arrived(recorder, record_text):
    actor = recorder()
    deliver(actor, TOPIC, record_text)

    assert actor.get_records(TOPIC) == [record_text]
    assert actor.share["lru_cache"][TOPIC] == record_text

# The ring buffer --------------------------------------------------------- #

def test_the_newest_record_reaches_the_shared_state(recorder):
    actor = recorder()
    deliver(actor, TOPIC, "first")

    assert actor.share["lru_cache"][TOPIC] == "first"
    assert actor.get_records(TOPIC) == ["first"]

def test_the_ring_buffer_keeps_the_newest_records(recorder):
    actor = recorder(ring_buffer_size=3)
    for text in ("one", "two", "three", "four"):
        deliver(actor, TOPIC, text)

    assert actor.get_records(TOPIC) == ["two", "three", "four"]
    assert actor.share["lru_cache"][TOPIC] == "four"

def test_each_topic_has_its_own_ring_buffer(recorder):
    actor = recorder()
    deliver(actor, TOPIC, "mine")
    deliver(actor, OTHER, "theirs")

    assert actor.get_records(TOPIC) == ["mine"]
    assert actor.get_records(OTHER) == ["theirs"]

def test_a_topic_never_recorded_has_no_records(recorder):
    assert recorder().get_records("aiko/absent/1/1/log") == []

# The eviction leak, which is what this Epic set out to close ------------- #

def test_an_evicted_topic_loses_its_shared_state(recorder):
    """The leak: nothing called ECProducer.remove(), so a consumer kept
    the evicted topic's last log record for ever"""

    actor = recorder(lru_cache_size=2)
    deliver(actor, "a/1/1/1/log", "first")
    deliver(actor, "b/1/1/1/log", "second")
    deliver(actor, "c/1/1/1/log", "third")        # evicts a/1/1/1/log

    assert "lru_cache.a/1/1/1/log" in actor.ec_producer.removes
    assert "a/1/1/1/log" not in actor.share["lru_cache"]
    assert sorted(actor.share["lru_cache"]) == ["b/1/1/1/log", "c/1/1/1/log"]

def test_recording_a_topic_again_keeps_it(recorder):
    """The LRU order is what decides, so a topic that keeps logging is not
    the one evicted"""

    actor = recorder(lru_cache_size=2)
    deliver(actor, "a/1/1/1/log", "first")
    deliver(actor, "b/1/1/1/log", "second")
    deliver(actor, "a/1/1/1/log", "again")        # a is now the most recent
    deliver(actor, "c/1/1/1/log", "third")        # so b is evicted

    assert "b/1/1/1/log" not in actor.share["lru_cache"]
    assert "a/1/1/1/log" in actor.share["lru_cache"]

def test_an_eviction_is_counted(recorder):
    actor = recorder(lru_cache_size=1)
    deliver(actor, "a/1/1/1/log", "first")
    deliver(actor, "b/1/1/1/log", "second")

    assert actor.share["metrics"]["evicted"] == 1
    assert actor.share["metrics"]["topics"] == 1

# The statistics the module's own To Do asked for ------------------------ #

def test_the_records_and_topics_are_counted(recorder):
    actor = recorder()
    deliver(actor, TOPIC, "one")
    deliver(actor, TOPIC, "two")
    deliver(actor, OTHER, "three")

    assert actor.share["metrics"]["records"] == 3
    assert actor.share["metrics"]["topics"] == 2

def test_a_counter_a_client_falsified_is_corrected(recorder):
    """A share item is writable from the "control" topic.  The count is
    held by the Recorder, so "string + 1" is never evaluated"""

    actor = recorder()
    deliver(actor, TOPIC, "one")
    actor.ec_producer.update("metrics.records", "0")     # falsified

    deliver(actor, TOPIC, "two")

    assert actor.share["metrics"]["records"] == 2

# The sizes, which a client may change ----------------------------------- #

def test_the_defaults_are_what_the_source_intends():
    assert LRU_CACHE_SIZE == 128 and RING_BUFFER_SIZE == 128

def test_the_sizes_are_published(recorder):
    actor = recorder(lru_cache_size=7, ring_buffer_size=9)

    assert actor.share["lru_cache_size"] == 7
    assert actor.share["ring_buffer_size"] == 9

def test_a_larger_ring_buffer_takes_effect(recorder):
    actor = recorder(ring_buffer_size=2)
    for text in ("one", "two", "three"):
        deliver(actor, TOPIC, text)
    assert actor.get_records(TOPIC) == ["two", "three"]

    actor._ec_producer_change_handler("update", "ring_buffer_size", "4")
    for text in ("four", "five"):
        deliver(actor, TOPIC, text)

    assert actor.get_records(TOPIC) == ["two", "three", "four", "five"]
    assert actor.share["ring_buffer_size"] == 4

def test_a_smaller_ring_buffer_keeps_the_newest(recorder):
    actor = recorder(ring_buffer_size=4)
    for text in ("one", "two", "three", "four"):
        deliver(actor, TOPIC, text)

    actor._ec_producer_change_handler("update", "ring_buffer_size", "2")

    assert actor.get_records(TOPIC) == ["three", "four"]

def test_a_smaller_lru_cache_evicts_at_once(recorder):
    actor = recorder(lru_cache_size=3)
    for name in "abc":
        deliver(actor, f"{name}/1/1/1/log", name)

    actor._ec_producer_change_handler("update", "lru_cache_size", "1")

    assert list(actor.share["lru_cache"]) == ["c/1/1/1/log"]
    assert actor.share["metrics"]["evicted"] == 2
    assert actor.share["metrics"]["topics"] == 1

@pytest.mark.parametrize("item_name", ["lru_cache_size", "ring_buffer_size"])
@pytest.mark.parametrize("value", ["0", "-1", "9999", "abc", ""])
def test_a_bad_size_leaves_the_one_in_force(recorder, item_name, value):
    actor = recorder(lru_cache_size=4, ring_buffer_size=3)
    in_force = actor.share[item_name]

    actor._ec_producer_change_handler("update", item_name, value)

    assert actor.share[item_name] == in_force
    assert (item_name, in_force) in actor.ec_producer.updates

def test_the_log_level_is_the_actors_now(recorder):
    """The Recorder had its own log_level handler and its own module
    logger, when it refined Service.  The Actor does both"""

    import logging

    actor = recorder()
    actor._ec_producer_change_handler("update", "log_level", "debug")
    assert actor.logger.level != logging.DEBUG      # not the Recorder's job

    actor.ec_producer_change_handler("update", "log_level", "DEBUG")
    assert actor.logger.level == logging.DEBUG      # the Actor's

def test_the_recorder_is_an_actor():
    """s_02_InterfaceComposition says Recorder refines Actor.  The spike
    refined Service, which is why a filter could only be set once"""

    from aiko_services.main.recorder import Recorder

    assert issubclass(Recorder, aiko.Actor)
    assert aiko.FunctionGate in Recorder.__mro__

def test_the_protocol_is_version_1():
    """A client discovers the complete text, so "recorder:0" has a different
    one.  The Dashboard selects its page with the name only"""

    from aiko_services.ide.tui.dashboard.recorder_plugin import plugins
    from aiko_services.main.recorder import PROTOCOL

    assert PROTOCOL == f"{aiko.SERVICE_PROTOCOL_AIKO}/recorder:1"
    assert "recorder" in plugins

def test_the_allow_list():
    """P12: "exit" has the one name for the end of the process, so "stop" is
    refused.  "recorder_handler" is a subscription callback, which no client
    calls"""

    from aiko_services.main.recorder import FUNCTIONS

    assert {"exit", "record_start", "record_stop", "set_log_level"}  \
        <= FUNCTIONS
    assert FUNCTIONS.isdisjoint({"stop", "recorder_handler", "run"})
    assert all(callable(getattr(RecorderImpl, name)) for name in FUNCTIONS)

def test_exit_is_a_normal_stop(recorder, monkeypatch):
    stops = []
    monkeypatch.setattr(aiko.process, "terminate",
        lambda exit_status=0: stops.append(exit_status))
    actor = recorder()
    posted = []
    actor._post_message = lambda topic, name, args: posted.append((name, args))

    actor._topic_in_handler(None, "t/in", "(stop)")
    actor._topic_in_handler(None, "t/in", "(exit)")
    assert posted == [("exit", [])]

    actor.exit()
    assert stops == [0]

def test_record_stop_keeps_the_stored_records(recorder):
    actor = recorder()
    deliver(actor, TOPIC, "text")

    actor.record_stop(TOPIC)

    assert actor.get_records(TOPIC) == ["text"]
    assert actor.share["lru_cache"][TOPIC] == "text"

def test_the_gate_denies_what_is_not_a_function(recorder):
    actor = recorder()
    posted = []
    actor._post_message = lambda topic, name, args: posted.append(name)

    for payload in ("(recorder_handler a b c)", "(_forget t)", "(run)"):
        actor._topic_in_handler(None, "t/in", payload)
    assert posted == []

    actor._topic_in_handler(None, "t/in", "(record_start aiko/+/+/+/out)")
    assert posted == ["record_start"]

# Recording a filter while it runs --------------------------------------- #

def test_the_filter_given_at_construction_is_recorded(recorder):
    actor = recorder()

    assert actor.share["filters"] == [TOPIC]

def test_another_filter_is_added(recorder):
    actor = recorder()
    actor.record_start("aiko/+/+/+/out")

    assert actor.share["filters"] == [TOPIC, "aiko/+/+/+/out"]

def test_recording_the_same_filter_twice_changes_nothing(recorder):
    actor = recorder()
    actor.record_start(TOPIC)

    assert actor.share["filters"] == [TOPIC]

def test_the_number_of_filters_has_a_maximum(recorder):
    actor = recorder()
    names = [TOPIC, *(f"aiko/{index}/+/+/log" for index in range(63))]
    for name in [*names, "aiko/other/+/+/log", *names]:
        actor.record_start(name)
    assert actor.share["filters"] == names

    actor.record_stop(TOPIC)                         # there is space again
    actor.record_start("aiko/other/+/+/log")
    assert actor.share["filters"] == [*names[1:], "aiko/other/+/+/log"]

def test_a_filter_is_stopped(recorder):
    actor = recorder()
    actor.record_start("aiko/+/+/+/out")
    actor.record_stop(TOPIC)

    assert actor.share["filters"] == ["aiko/+/+/+/out"]

def test_stopping_a_filter_that_was_never_recorded(recorder):
    actor = recorder()
    actor.record_stop("aiko/+/+/+/out")

    assert actor.share["filters"] == [TOPIC]

# The LRU cache utility it depends on ------------------------------------ #

def test_the_cache_reports_what_it_evicted():
    cache = LRUCache(2)

    assert cache.put("a", 1) is None
    assert cache.put("b", 2) is None
    assert cache.put("c", 3) == ("a", 1)

def test_refreshing_an_item_evicts_nothing():
    cache = LRUCache(2)
    cache.put("a", 1)
    cache.put("b", 2)

    assert cache.put("a", 9) is None
    assert cache.get("a") == 9

def test_a_resize_reports_each_eviction():
    cache = LRUCache(3)
    for key, value in (("a", 1), ("b", 2), ("c", 3)):
        cache.put(key, value)

    assert cache.resize(1) == [("a", 1), ("b", 2)]
    assert len(cache) == 1

def test_a_resize_that_evicts_nothing():
    cache = LRUCache(2)
    cache.put("a", 1)

    assert cache.resize(8) == []
    assert cache.size == 8

def test_a_cache_size_below_one_is_refused():
    with pytest.raises(ValueError):
        LRUCache(2).resize(0)

# --------------------------------------------------------------------------- #

# Overlapping filters ----------------------------------------------------- #

@pytest.fixture
def process(monkeypatch):
    """A process of its own, which delivers a message as the event loop does"""

    process = ProcessImplementation()
    for name in ("add_message_handler", "remove_message_handler"):
        monkeypatch.setattr(aiko.process, name, getattr(process, name))
    return process

def send_to(process, topic, payload):
    process.on_message_queue_handler(
        SimpleNamespace(topic=topic, payload=payload), "message")

def test_overlapping_filters_store_a_record_one_time(recorder, process):
    """One message that agrees with three filters is one record, also after
    one of the filters is removed"""

    actor = recorder()
    actor.record_start("aiko/+/+/+/log")
    actor.record_start("aiko/host/+/+/log")

    send_to(process, TOPIC, b"first")
    actor.record_stop("aiko/host/+/+/log")
    send_to(process, TOPIC, b"second")

    assert actor.get_records(TOPIC) == ["first", "second"]
    assert actor.share["metrics"]["records"] == 2

# A payload that is not text ---------------------------------------------- #

@pytest.mark.parametrize("topic_filter", [TOPIC, "aiko/+/+/+/log"])
def test_a_payload_that_is_not_text_is_a_record(
    recorder, process, topic_filter):

    actor = recorder()
    actor.record_start(topic_filter)

    send_to(process, TOPIC, b"\xff\xfe\x00")
    assert actor.share["lru_cache"][TOPIC] == "binary: 3 bytes"
    send_to(process, TOPIC, "clé".encode())

    assert actor.get_records(TOPIC) == [b"\xff\xfe\x00", "clé"]
    assert actor.share["lru_cache"][TOPIC] == "clé"

# One subscription for filters that overlap -------------------------------- #

LOGS = "aiko/+/+/+/log"
HOST_LOGS = "aiko/host/+/+/log"
OTHER_LOGS = "aiko/other/+/+/log"

def topics_of(process):
    """The subscriptions, without those of each Actor"""

    return sorted(topic for topic in process._message_handlers
                  if not topic.endswith(("/in", "/control")))

def test_filters_that_overlap_have_one_subscription(recorder, process):
    actor = recorder()                              # it records TOPIC
    actor.record_start(HOST_LOGS)
    actor.record_start(LOGS)
    actor.record_start("aiko/+/+/+/out")

    assert topics_of(process) == [LOGS, "aiko/+/+/+/out"]
    assert actor.share["filters"] == [TOPIC, HOST_LOGS, LOGS, "aiko/+/+/+/out"]

def test_a_wider_subscription_records_only_what_a_filter_has(
    recorder, process):
    """The two filters are parts of one subscription, which has more topics
    than both.  Four filters are active"""

    actor = recorder(lru_cache_size=9)
    actor.record_start("aiko/host/+/2/log")
    actor.record_start("aiko/+/7/2/log")
    actor.record_start("aiko/+/+/+/out")
    assert topics_of(process) == [
        "aiko/+/+/+/out", "aiko/+/+/2/log", TOPIC]

    expected = {TOPIC, "aiko/host/5/2/log", "aiko/other/7/2/log",
                "aiko/host/7/2/log", "aiko/other/5/2/out"}
    for topic in [*expected, "aiko/other/5/2/log"]:
        send_to(process, topic, b"text")

    assert {topic for topic in expected
            if actor.get_records(topic) == ["text"]} == expected
    assert actor.get_records("aiko/other/5/2/log") == []
    assert actor.share["metrics"]["records"] == len(expected)

def test_the_subscription_follows_the_filters(recorder, process):
    actor = recorder()
    actor.record_start(OTHER_LOGS)
    actor.record_start(LOGS)
    assert topics_of(process) == [LOGS]

    actor.record_stop(LOGS)
    assert topics_of(process) == [TOPIC, OTHER_LOGS]

    actor.record_stop(TOPIC)
    actor.record_stop(OTHER_LOGS)
    assert topics_of(process) == []

    actor.record_start(LOGS)
    send_to(process, TOPIC, b"text")
    assert actor.get_records(TOPIC) == ["text"]

def test_a_change_of_filters_has_no_time_with_no_subscription(
    recorder, process, monkeypatch):
    """The new subscription is first, so that no message is lost"""

    calls = []
    for name in ("add_message_handler", "remove_message_handler"):
        def record(handler, topic, *arguments, name=name, **options):
            calls.append((name[:3], topic))
            getattr(process, name)(handler, topic, *arguments, **options)
        monkeypatch.setattr(aiko.process, name, record)
    actor = recorder()
    calls.clear()

    actor.record_start(LOGS)
    actor.record_stop(LOGS)

    assert calls == [
        ("add", LOGS), ("rem", TOPIC), ("add", TOPIC), ("rem", LOGS)]

@pytest.mark.parametrize("topic_filter",
    ["", "a#", "aiko/#/log", "aiko/b+/log", ["aiko/+"], None])
def test_a_filter_that_is_not_valid_is_refused(
    recorder, process, topic_filter):

    actor = recorder()
    actor.record_start(topic_filter)

    assert actor.share["filters"] == [TOPIC]
    assert topics_of(process) == [TOPIC]

# Usage
# ~~~~~
# pytest [-s] unit/test_share.py
#
# Unit tests for the share.py Interface / Implementation conversion
# (e_10 §2.1, 2026-07-13): composed ECProducer / ECConsumer construction,
# the deprecated one-release positional-construction shim, and the ECCache
# local replica.  Wire behaviour (leases, share requests, sync) needs a
# broker and belongs to the e_06 integration / golden-trace work — these
# tests cover construction, local reads and handler bookkeeping only.
#
# To Do
# ~~~~~
# - None, yet !

import aiko_services as aiko
from aiko_services.main.context import Context


def _make_actor(name):
    class TShareActor(aiko.Actor):  # synthesized __init__ (ADR-021)
        pass
    TShareActor.__name__ = f"TShareActor_{name}"
    return aiko.compose_instance(TShareActor, aiko.actor_args(name))


def test_actor_ec_producer_is_composed():
    actor = _make_actor("t_share_actor")
    assert isinstance(actor.ec_producer, aiko.ECProducer)
    assert isinstance(actor.ec_producer, aiko.ECProducerImpl)
    actor.ec_producer.update("lifecycle", "testing")
    assert actor.ec_producer.get("lifecycle") == "testing"
    assert actor.share["lifecycle"] == "testing"

def test_ec_producer_deprecated_positional_shim():
    # One-release shim: "ECProducer(service, share)" still works, returning
    # the composed Implementation
    actor = _make_actor("t_share_shim")
    share = {"key_1": "value_1"}
    producer = aiko.ECProducer(actor, share)
    assert isinstance(producer, aiko.ECProducerImpl)
    assert producer.get("key_1") == "value_1"
    producer.update("key_2.nested", "value_2")
    assert producer.get("key_2.nested") == "value_2"
    producer.remove("key_1")
    assert producer.get("key_1") is None

def test_ec_consumer_deprecated_positional_shim():
    actor = _make_actor("t_share_consumer")
    cache = {}
    consumer = aiko.ECConsumer(
        actor, 0, cache, f"{actor.topic_path}/control")
    assert isinstance(consumer, aiko.ECConsumerImpl)
    events = []
    consumer.add_handler(
        lambda consumer_id, command, name, value:
            events.append((command, name, value)))
    consumer.terminate()
    assert consumer.cache_state == "empty"

def test_ec_cache_local_get_and_handlers():
    actor = _make_actor("t_share_cache")
    cache = aiko.compose_instance(aiko.ECCacheImpl, aiko.ec_cache_args(
        actor, aiko.ServiceFilter("*", "t_producer", "*", "*", "*", "*")))
    assert cache.get("anything", default="fallback") == "fallback"

    # A producer appears (simulated discovery event, no broker required)
    topic_path = "aiko/host/1234/1"
    cache._service_change_handler("add",
        [topic_path, "t_producer", "*", "*", "*", []])
    assert topic_path in cache.consumers
    assert isinstance(cache.consumers[topic_path], aiko.ECConsumerImpl)

    # Local, non-blocking reads from the replica
    cache.caches[topic_path]["battery"] = {"percent": "82"}
    assert cache.get("battery.percent") == "82"           # sole producer
    assert cache.get("battery.percent", topic_path=topic_path) == "82"
    assert cache.get("absent", default=0) == 0

    # Filtered update call-backs (local callable — P12: mobile predicates
    # are refused until the sandboxed predicate language ships)
    seen = []
    cache.add_handler(
        lambda tp, command, name, value: seen.append((tp, name, value)),
        filter=lambda name, value: name.startswith("battery"))
    assert seen == [(topic_path, "battery.percent", "82")]  # replay
    relay = cache._make_consumer_relay_handler(topic_path)
    relay(1, "update", "battery.percent", "81")
    relay(1, "update", "screen.detail", "off")              # filtered out
    assert seen[-1] == (topic_path, "battery.percent", "81")
    assert len(seen) == 2

    # Producer disappears; replica and consumer are cleaned up
    cache._service_change_handler("remove",
        [topic_path, "t_producer", "*", "*", "*", []])
    assert cache.consumers == {}
    assert cache.get("battery.percent", default=None) is None
    cache.terminate()


# --------------------------------------------------------------------------- #
# ServicesCache: a bounded warning when the Registrar never replies

class _StubService:
    topic_path = "aiko/t_host/1/1"

    def add_message_handler(self, handler, topic, binary=False):
        pass

    def remove_message_handler(self, handler, topic):
        pass


class _Connected:
    def __init__(self, connected):
        self.connected = connected

    def is_connected(self, state):
        return self.connected


def test_services_cache_warns_once_when_the_registrar_is_silent(monkeypatch):
    import aiko_services.main.share as share_module
    from aiko_services.main import aiko as process_data

    published, warnings = [], []
    stub = type("Message", (), {"publish": lambda self, topic, payload:
                                published.append((topic, payload))})()
    monkeypatch.setattr(process_data, "message", stub)
    monkeypatch.setattr(process_data, "registrar", {"topic_path": "aiko/dead/9/1"})
    monkeypatch.setattr(share_module._LOGGER, "warning", warnings.append)
    cache = share_module.ServicesCache(_StubService())
    try:
        cache._connection_state_handler(_Connected(True), None)
        assert published[-1][0] == "aiko/dead/9/1/in" and cache._reply_timer_pending
        cache._reply_timer()                             # no (item_count ...)
        assert len(warnings) == 1 and "aiko/dead/9/1" in warnings[0]
        assert "mosquitto_pub" in warnings[0] and not cache._reply_timer_pending

        cache._connection_state_handler(_Connected(False), None)   # reset
        cache._connection_state_handler(_Connected(True), None)
        assert cache._reply_timer_pending
        cache.registrar_share_handler(None, "t", "(item_count 0)")   # a reply
        assert not cache._reply_timer_pending

        cache._connection_state_handler(_Connected(False), None)
        cache._connection_state_handler(_Connected(True), None)
        cache._connection_state_handler(_Connected(False), None)   # lost: cancelled
        assert not cache._reply_timer_pending and len(warnings) == 1
    finally:
        process_data.connection.remove_handler(cache._connection_state_handler)
        cache._reply_timer_cancel()

# ECProducer incremental updates must survive the wire: values that contain
# white space, parenthesis, nested lists or are empty, round-trip through an
# ECConsumer cache unchanged

class _FakeMessage:
    def __init__(self):
        self.published = []

    def publish(self, topic, payload, retain=False, wait=False):
        self.published.append((topic, payload))

    def subscribe(self, topics):
        pass

    def unsubscribe(self, topics):
        pass

class _FakeLease:
    def __init__(self, lease_uuid, filter="*"):
        self.lease_uuid = lease_uuid
        self.filter = filter

def test_ec_producer_incremental_update_round_trip(monkeypatch):
    from aiko_services.main import share as share_module

    fake_message = _FakeMessage()
    monkeypatch.setattr(share_module.aiko, "message", fake_message)

    actor = _make_actor("t_share_round_trip")
    producer = actor.ec_producer
    producer.leases["consumer/in"] = _FakeLease("consumer/in")
    cache = {}
    consumer = aiko.ECConsumer(actor, 0, cache, f"{actor.topic_path}/control")

    values = {
        "words": "two words",
        "parens": "f(x) = (y)",
        "listed": ["a", "b c"],
        "empty": "",
        "number": "42",
        "nested.item": "deep value",
    }
    for item_name, item_value in values.items():
        producer.update(item_name, item_value)
    producer.remove("number")

    for topic, payload in fake_message.published:
        if topic == "consumer/in":
            consumer._consumer_handler(None, topic, payload)

    assert cache["words"] == "two words"
    assert cache["parens"] == "f(x) = (y)"
    assert cache["listed"] == ["a", "b c"]
    assert cache["empty"] == ""
    assert "number" not in cache
    assert cache["nested"]["item"] == "deep value"
    consumer.terminate()

def test_ec_consumer_share_request_filter_list(monkeypatch):
    from aiko_services.main import share as share_module

    fake_message = _FakeMessage()
    monkeypatch.setattr(share_module.aiko, "message", fake_message)

    actor = _make_actor("t_share_request")
    consumer = aiko.ECConsumer(actor, 0, {}, "producer/control")
    consumer.filter = ["lifecycle", "metrics.running"]
    consumer._share_request(lease_time=60)

    topic, payload = fake_message.published[-1]
    assert topic == "producer/control"
    command, parameters = share_module.parse(payload)
    response_topic, lease_time, filter = \
        actor.ec_producer._ec_parse_share(command, parameters)
    assert response_topic == consumer.topic_share_in
    assert lease_time == 60
    assert filter == ["lifecycle", "metrics.running"]
    consumer.terminate()

def _consumer_values(monkeypatch, name, handlers, payloads):
    """What a consumer has after a client sends "payloads" """

    from aiko_services.main import share as share_module

    fake_message = _FakeMessage()
    monkeypatch.setattr(share_module.aiko, "message", fake_message)
    actor = _make_actor(name)
    producer = actor.ec_producer
    producer.update("size", 4)
    producer.handlers.clear()
    producer.handlers = dict.fromkeys(handler(producer)
        for handler in handlers)                     # in this order
    producer.leases["consumer/in"] = _FakeLease("consumer/in")
    fake_message.published.clear()
    for payload in payloads:
        producer._producer_handler(
            share_module.aiko, producer.topic_in, payload)
    return actor, [payload for topic, payload in fake_message.published
                   if topic == "consumer/in"]

def _refuse(producer):
    """A handler that refuses each value other than 4"""

    def handler(command, item_name, item_value):
        if item_name == "size" and item_value != 4:
            producer.update("size", 4)
    return handler

def test_a_correction_in_a_handler_is_the_last_value(monkeypatch):
    """The handlers were called before the value of the client was published,
    so each consumer kept the value that the Actor refused"""

    actor, payloads = _consumer_values(monkeypatch, "t_share_correct",
        [_refuse], ["(update size 99)", "(remove size)"])

    assert payloads == ["(update size 99)", "(update size 4)",
                        "(remove size)", "(update size 4)"]
    assert actor.share["size"] == 4
    assert actor.ec_producer._changes == {}

def test_each_handler_has_the_correction_last(monkeypatch):
    first, second = [], []

    def record(values):
        return lambda producer:  \
            lambda command, name, value: values.append(value)

    _consumer_values(monkeypatch, "t_share_handlers",
        [record(first), _refuse, record(second)], ["(update size 99)"])

    assert first == ["99", 4]
    assert second == [4]                  # not the refused value, after it

def test_a_handler_can_remove_an_item(monkeypatch):
    def handler(producer):
        return lambda command, name, value:  \
            producer.remove(name) if command == "add" else None

    actor, payloads = _consumer_values(monkeypatch, "t_share_remove",
        [handler], ["(add unknown 1)"])

    assert payloads == ["(add unknown 1)", "(remove unknown)"]
    assert "unknown" not in actor.share

def test_an_error_in_a_handler_does_not_stop_the_publication(monkeypatch):
    import pytest

    def handler(producer):
        def raise_error(command, name, value):
            raise ValueError("size")
        return raise_error

    with pytest.raises(ValueError):
        _consumer_values(monkeypatch, "t_share_error",
            [handler], ["(update size 5)"])
    from aiko_services.main import share as share_module
    assert ("consumer/in", "(update size 5)") in  \
        share_module.aiko.message.published

# Keys that have a dot ----------------------------------------------------- #

def test_the_name_of_an_item():
    from aiko_services.main.share import _ec_parse_item_path

    for keys, name in (
        (("lifecycle",), "lifecycle"), (("metrics", "cpu"), "metrics.cpu"),
        (("a", "h.lan/1/0/log"), "a.h%2Elan/1/0/log"),
        (("a.b", "c.d"), "a%2Eb.c%2Ed"), (("a", "50%"), "a.50%"),
        (("a", "%2E"), "a.%252E"), (("a", "%25"), "a.%2525"),
        (("a", "%252E."), "a.%25252E%2E"), (("a", 1), "a.1")):
        assert aiko.ec_item_name(*keys) == name
        assert _ec_parse_item_path(name) == [str(key) for key in keys]

def test_a_key_with_a_dot_arrives_at_a_consumer(monkeypatch):
    """The snapshot, each change, and the filter"""

    from aiko_services.main import share as share_module

    key = "aikotest/host.example.lan/1/0/log"
    name = aiko.ec_item_name("lru_cache", key)
    fake_message = _FakeMessage()
    monkeypatch.setattr(share_module.aiko, "message", fake_message)
    actor = _make_actor("t_share_dots")
    producer = actor.ec_producer
    cache = {}
    consumer = aiko.ECConsumer(actor, 0, cache, f"{actor.topic_path}/control")

    def caches():
        for topic, payload in fake_message.published:
            if topic == "consumer/in":
                consumer._consumer_handler(None, topic, payload)
        fake_message.published.clear()
        return cache.get("lru_cache")

    producer.update(name, "one")
    assert actor.share["lru_cache"] == {key: "one"}
    assert producer.get(name) == "one"
    producer._synchronize("consumer/in", ["lru_cache"])
    assert caches() == {key: "one"}
    cache.clear()
    producer._synchronize("consumer/in", [name])
    assert caches() == {key: "one"}

    producer.leases["consumer/in"] = _FakeLease("consumer/in")
    producer.update(name, "two")
    assert caches() == {key: "two"}
    producer.remove(name)
    assert caches() == {}
    assert actor.share["lru_cache"] == {}
    consumer.terminate()

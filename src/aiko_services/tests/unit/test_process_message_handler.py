# Aiko Services tests: message handlers of the process
# ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
# add_message_handler() and remove_message_handler() of ProcessImplementation,
# for a literal topic, a topic with a wildcard and a topic of bytes.  A message
# goes through on_message_queue_handler(), as the event loop does it.  No MQTT
# server is necessary: a double has the subscriptions.
#
# Usage
# ~~~~~
# pytest src/aiko_services/tests/unit/test_process_message_handler.py

from collections import namedtuple

import pytest

from aiko_services.main import MESSAGE_IGNORED
from aiko_services.main import process as process_module
from aiko_services.main.process import ProcessData, ProcessImplementation

BYTES = b"\xff\xfe\x00"                      # not UTF-8 text
LITERAL = "test/host/1/0/image"
TOPIC = "test/host/1/0/log"
WILDCARD = "test/+/+/+/log"
WILDCARD_ALL = "test/host/1/0/#"
WILDCARD_HOST = "test/host/+/+/log"

Message = namedtuple("Message", "topic payload")

class FakeMessage:
    """The subscriptions, in place of an MQTT connection"""

    def __init__(self):
        self.topics = []

    def subscribe(self, topic):
        self.topics.append(topic)

    def unsubscribe(self, topic):
        self.topics.remove(topic)

@pytest.fixture
def message(monkeypatch):
    fake_message = FakeMessage()
    monkeypatch.setattr(ProcessData, "message", fake_message)
    return fake_message

@pytest.fixture
def process(message):
    """A process of its own.  The process of the other tests stays as it is"""

    return ProcessImplementation()

class Handler:
    def __init__(self, result=None):
        self.payloads = []
        self.result = result

    def handle(self, _aiko, topic, payload_in):
        self.payloads.append(payload_in)
        return self.result

def deliver(process, topic, payload=b"text"):
    process.on_message_queue_handler(Message(topic, payload), "message")

# Removal ----------------------------------------------------------------- #

@pytest.mark.parametrize("topic", [WILDCARD, WILDCARD_ALL])
def test_remove_a_wildcard(process, message, topic):
    handler = Handler()
    process.add_message_handler(handler.handle, topic)
    deliver(process, TOPIC)
    assert handler.payloads == ["text"]

    process.remove_message_handler(handler.handle, topic)

    assert message.topics == []
    assert process.topic_matcher(TOPIC, process._message_handlers) == []

def test_remove_a_binary_topic(process, message):
    handler = Handler()
    process.add_message_handler(handler.handle, LITERAL, binary=True)
    deliver(process, LITERAL, BYTES)
    assert handler.payloads == [BYTES]

    process.remove_message_handler(handler.handle, LITERAL)
    assert message.topics == []

    process.add_message_handler(handler.handle, LITERAL)
    deliver(process, LITERAL)
    assert handler.payloads == [BYTES, "text"]        # text, and not bytes

def test_remove_a_binary_wildcard(process, message):
    """The topic is in both collections, and must leave both"""

    handler = Handler()
    process.add_message_handler(handler.handle, WILDCARD, binary=True)
    process.remove_message_handler(handler.handle, WILDCARD)

    assert message.topics == []
    assert process._message_handlers_binary_topics == {}
    assert process._message_handlers_wildcard_topics == []

@pytest.mark.parametrize("topic, binary, payload", [
    (TOPIC, False, b"text"), (WILDCARD, False, b"text"),
    (LITERAL, True, BYTES)])
def test_a_message_after_the_removal_is_ignored(
    process, topic, binary, payload):
    """A message can wait in the queue when its handler is removed.  An
    exception here ends the event loop, and thus the process"""

    handler = Handler()
    process.add_message_handler(handler.handle, topic, binary=binary)
    process.remove_message_handler(handler.handle, topic)

    deliver(process, LITERAL if binary else TOPIC, payload)

    assert handler.payloads == []

@pytest.mark.parametrize("topic", [TOPIC, WILDCARD])
def test_a_second_handler_stays(process, message, topic):
    first, second = Handler(), Handler()
    process.add_message_handler(first.handle, topic)
    process.add_message_handler(second.handle, topic)

    process.remove_message_handler(first.handle, topic)
    deliver(process, TOPIC)

    assert message.topics == [topic]
    assert (first.payloads, second.payloads) == ([], ["text"])

@pytest.mark.parametrize("topic", [TOPIC, WILDCARD])
def test_add_again_after_the_removal(process, message, topic):
    handler = Handler()
    for _ in range(3):
        process.add_message_handler(handler.handle, topic)
        process.remove_message_handler(handler.handle, topic)
    process.add_message_handler(handler.handle, topic)

    deliver(process, TOPIC)

    assert message.topics == [topic]
    assert handler.payloads == ["text"]

def test_remove_a_handler_that_is_not_there(process, message):
    handler, other = Handler(), Handler()
    process.add_message_handler(handler.handle, WILDCARD)

    process.remove_message_handler(other.handle, WILDCARD)
    process.remove_message_handler(handler.handle, TOPIC)
    deliver(process, TOPIC)

    assert message.topics == [WILDCARD]
    assert handler.payloads == ["text"]

# Overlapping filters ----------------------------------------------------- #

def test_one_message_calls_a_handler_one_time(process):
    handler, other = Handler(), Handler()
    for topic in (WILDCARD, WILDCARD_HOST, WILDCARD_ALL, TOPIC):
        process.add_message_handler(handler.handle, topic)
    process.add_message_handler(other.handle, WILDCARD_HOST)

    deliver(process, TOPIC)

    assert handler.payloads == ["text"]
    assert other.payloads == ["text"]

def test_the_same_method_of_two_objects_is_two_handlers(process):
    handlers = [Handler(), Handler()]
    for handler in handlers:
        process.add_message_handler(handler.handle, WILDCARD)

    deliver(process, TOPIC)

    assert [handler.payloads for handler in handlers] == [["text"], ["text"]]

def test_a_handler_that_returns_true_ends_the_dispatch(process):
    first, second = Handler(result=True), Handler()
    process.add_message_handler(first.handle, TOPIC)
    process.add_message_handler(second.handle, WILDCARD)

    deliver(process, TOPIC)

    assert (first.payloads, second.payloads) == (["text"], [])

# A payload that is not text ---------------------------------------------- #

@pytest.fixture
def warnings(monkeypatch):
    texts = []
    monkeypatch.setattr(process_module._LOGGER_PROCESS, "warning",
        lambda text, *_: texts.append(text))
    return texts

@pytest.mark.parametrize("topic", [TOPIC, WILDCARD])
def test_a_payload_that_is_not_text_is_ignored(process, warnings, topic):
    """An exception here ends the event loop, and thus the process"""

    handler = Handler()
    process.add_message_handler(handler.handle, topic)

    deliver(process, TOPIC, BYTES)
    deliver(process, TOPIC)

    assert handler.payloads == ["text"]
    assert len(warnings) == 1 and TOPIC in warnings[0]

@pytest.mark.parametrize("topic", [TOPIC, WILDCARD, WILDCARD_ALL])
def test_a_binary_handler_gets_the_original_bytes(process, warnings, topic):
    handler = Handler()
    process.add_message_handler(handler.handle, topic, binary=True)

    deliver(process, TOPIC, BYTES)
    deliver(process, TOPIC)

    assert handler.payloads == [BYTES, b"text"]
    assert warnings == []

def test_each_handler_gets_the_form_of_its_own_topic(process, warnings):
    binary, text = Handler(), Handler()
    process.add_message_handler(binary.handle, TOPIC, binary=True)
    process.add_message_handler(text.handle, WILDCARD)

    deliver(process, TOPIC)
    deliver(process, TOPIC, BYTES)

    assert binary.payloads == [b"text", BYTES]
    assert text.payloads == ["text"]
    assert len(warnings) == 1

@pytest.mark.parametrize("binary_first", [False, True])
def test_two_handlers_of_one_topic_get_their_own_form(process, binary_first):
    binary, text = Handler(), Handler()
    for is_binary in (binary_first, not binary_first):
        process.add_message_handler(
            (binary if is_binary else text).handle, TOPIC, binary=is_binary)

    deliver(process, TOPIC)
    assert (binary.payloads, text.payloads) == ([b"text"], ["text"])

    process.remove_message_handler(binary.handle, TOPIC)
    process.add_message_handler(binary.handle, TOPIC)
    deliver(process, TOPIC)
    assert (binary.payloads[1:], text.payloads[1:]) == (["text"], ["text"])

# Which filter agrees with a topic ----------------------------------------- #

@pytest.mark.parametrize("topic_filter, topic", [
    ("test/#", TOPIC), ("#", TOPIC), ("test/+/#", TOPIC),
    ("test/host/#", TOPIC)])
def test_a_filter_for_many_levels(process, topic_filter, topic):
    handler = Handler()
    process.add_message_handler(handler.handle, topic_filter)

    deliver(process, topic)

    assert handler.payloads == ["text"]

@pytest.mark.parametrize("topic_filter", ["test/+/log", "test/+/2/+/log"])
def test_a_filter_for_other_topics(process, topic_filter):
    """The process also gets this topic, for its other handler"""

    handler, other = Handler(), Handler()
    process.add_message_handler(handler.handle, topic_filter)
    process.add_message_handler(other.handle, WILDCARD)

    deliver(process, TOPIC)

    assert (handler.payloads, other.payloads) == ([], ["text"])

# Counts of messages ------------------------------------------------------- #

@pytest.mark.parametrize("results, payload, handled", [
    ([None], b"text", True), ([True], b"text", True),
    ([], b"text", False), ([MESSAGE_IGNORED], b"text", False),
    ([MESSAGE_IGNORED, None], b"text", True),
    ([MESSAGE_IGNORED, MESSAGE_IGNORED], b"text", False),
    ([None], b"\xff", False)])                       # it is not UTF-8 text
def test_each_message_is_handled_or_ignored(
    process, message, results, payload, handled):

    handlers = [Handler(result) for result in results]
    for handler in handlers:
        process.add_message_handler(handler.handle, TOPIC)

    deliver(process, TOPIC, payload)

    assert process.message_counts == {
        "received": 1, "handled": int(handled), "ignored": int(not handled)}
    if payload == b"text" and True not in results:   # "ignored" stops none
        assert all(handler.payloads == ["text"] for handler in handlers)

def test_a_message_whose_handler_fails_is_ignored(process, message, capsys):
    def handler(_aiko, topic, payload_in):
        raise ValueError(topic)
    message.publish = lambda topic, payload: None
    process.add_message_handler(handler, TOPIC)

    deliver(process, TOPIC)

    assert process.message_counts == {
        "received": 1, "handled": 0, "ignored": 1}

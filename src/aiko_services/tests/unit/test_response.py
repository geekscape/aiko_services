# Aiko Services tests: the sender and the reader of replies
# ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
# The contract is in documentation/concepts/recorder.md, "Replies" and "Rules
# for a client".  Each message can be lost.  No MQTT server is necessary.
#
# Usage
# ~~~~~
# pytest src/aiko_services/tests/unit/test_response.py

import pytest

import aiko_services as aiko
from aiko_services.main import event, response
from aiko_services.main.response import (
    ResponseReader, check_topic_response, response_messages, send_response
)
from aiko_services.main.utilities import parse

@pytest.fixture
def replies():
    return []

@pytest.fixture
def reader(replies):
    reader = ResponseReader(replies.append, timeout=60)
    reader.start()
    yield reader
    reader.stop()

def deliver(reader, *payloads):
    for payload in payloads:
        reader._message_handler(None, reader.topic_response, payload)

def timers():
    handlers, timer = [], event.event_list.head
    while timer:
        handlers.append(timer.handler)
        timer = timer.next
    return handlers

def test_a_complete_reply(reader, replies):
    deliver(reader, "(item_count 2)", "(response (a 1) (b 2))")
    assert replies == []
    deliver(reader, "(response (c 3))")

    (reply, ) = replies
    assert reply.is_complete
    assert reply.items == [["a", "1"], ["b", "2"], ["c", "3"]]

def test_an_empty_reply_is_complete(reader, replies):
    deliver(reader, "(item_count 0)")
    assert (replies[0].is_complete, replies[0].items) == (True, [])

@pytest.mark.parametrize("lost", [1, 2, 3])
def test_the_reader_keeps_the_part_that_arrived(reader, replies, lost):
    messages = ["(item_count 3)", "(response (a 1))", "(response (b 2))",
                "(response (c 3))"]
    deliver(reader, *(message for index, message in enumerate(messages)
                      if index != lost))
    assert replies == []

    reader._timeout_timer()

    (reply, ) = replies
    assert not reply.is_complete
    assert reply.items == [item for index, item in enumerate(
        ["", ["a", "1"], ["b", "2"], ["c", "3"]]) if index not in (0, lost)]

def test_a_lost_item_count_is_not_an_empty_reply(reader, replies):
    deliver(reader, "(response (a 1))", "(response (b 2))")
    assert replies == []

    reader._timeout_timer()

    assert not replies[0].is_complete
    assert replies[0].items == [["a", "1"], ["b", "2"]]

def test_no_reply_is_not_an_empty_reply(reader, replies):
    reader._timeout_timer()
    assert (replies[0].is_complete, replies[0].items) == (False, [])

def test_a_late_message_is_ignored(reader, replies):
    deliver(reader, "(item_count 2)", "(response (a 1))")
    reader._timeout_timer()

    deliver(reader, "(response (b 2))", "(item_count 0)")
    reader._timeout_timer()

    assert len(replies) == 1 and replies[0].items == [["a", "1"]]

@pytest.mark.parametrize("payload", ["(item_count x)", "(item_count -1)",
    "(item_count)", "(item_count (1))", "(other)", "(response 80:a)", ""])
def test_a_message_that_is_not_correct_is_ignored(reader, replies, payload):
    deliver(reader, payload, "(item_count 1)", payload, "(response (a 1))")
    assert replies[0].is_complete and replies[0].items == [["a", "1"]]

def test_the_handlers_are_removed(replies):
    """After a complete reply, after the timeout, and after stop()"""

    for end in (lambda reader: deliver(reader, "(item_count 0)"),
                lambda reader: reader._timeout_timer(),
                lambda reader: reader.stop()):
        reader = ResponseReader(replies.append)
        reader.start()
        assert reader.topic_response in aiko.process._message_handlers
        assert reader._timeout_timer in timers()
        end(reader)
        assert reader.topic_response not in aiko.process._message_handlers
        assert reader._timeout_timer not in timers()
    assert len(replies) == 2                         # stop() gives no reply

def test_each_request_has_its_own_topic(replies):
    topics = {ResponseReader(replies.append).topic_response
              for _ in range(100)}
    assert len(topics) == 100
    for topic in topics:
        assert check_topic_response(topic) == topic

NAMESPACE = aiko.process.topic_path_process.split("/")[0]

@pytest.mark.parametrize("name", ["in", "out", "response_1"])
def test_a_correct_response_topic(name):
    topic = f"{NAMESPACE}/host/1/0/{name}"
    assert check_topic_response(topic) == topic

@pytest.mark.parametrize("topic", ["", "a", None, ["a"], "+/host/1/0/out",
    f"{NAMESPACE}/host/1/0/#", f"{NAMESPACE}/host/1/0/+",
    f"other_{NAMESPACE}/host/1/0/out", f"{NAMESPACE}/service/registrar",
    f"{NAMESPACE}/host/1/0/log", f"{NAMESPACE}/host/1/0/state",
    f"{NAMESPACE}/host/1/0/", f"{NAMESPACE}/host/1/0/a\nb",
    f"{NAMESPACE}/{'x' * 300}/1/0/out"])
def test_a_response_topic_that_is_refused(topic):
    """A client names the topic that this process publishes to.  A reply on
    a log topic is a log record, and one on a state topic is a state"""

    with pytest.raises(ValueError):
        check_topic_response(topic)

@pytest.fixture
def published(monkeypatch):
    messages = []

    class Message:
        subscribe = unsubscribe = lambda self, topic: None

        def publish(self, topic, payload):
            messages.append((topic, payload))
    monkeypatch.setattr(aiko.aiko, "message", Message())
    connection = {"connected": True}
    monkeypatch.setattr(aiko.process.connection, "is_connected",
        lambda state: connection["connected"])
    messages_and_connection = (messages, connection)
    return messages_and_connection

def test_what_is_sent_is_what_is_read(published, reader, replies):
    messages, _ = published
    items = [("a", index, "text: (é)\n", "") for index in range(200)]

    assert send_response(reader.topic_response, items)

    assert messages[0] == (reader.topic_response, "(item_count 4)")
    deliver(reader, *(payload for _, payload in messages))
    assert replies[0].items == [
        ["a", str(index), "text: (é)\n", ""] for index in range(200)]

def test_nothing_is_sent_with_no_connection(published):
    """publish() waits up to 2 s for a connection, for each message"""

    messages, connection = published
    connection["connected"] = False
    assert not send_response("a/b", [("a", 1)])
    assert messages == []

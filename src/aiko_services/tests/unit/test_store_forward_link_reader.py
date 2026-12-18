# Usage
# ~~~~~
# pytest [-s] unit/test_store_forward_link_reader.py
#
# Unit tests of the receiving end of a StoreForward link with
# "store_state: producer" (MVP plan Y4.1 to Y4.5): StoreForwardLinkReceiver
# and LinkSegmentReader on the null transport, with the real sending end
# (StoreForwardSender and StoreForwardMessageNull) and real segments
# (SegmentWriter and TextCodec).  A "database" function plays the elements
# between ReadStoreForward and CommitStoreForward.  No network, no MQTT
# server and no event loop
#
# To Do
# ~~~~~
# - None, yet !

import hashlib
import os
import time
import uuid

import pytest

pytest.importorskip("paho.mqtt.client")

from aiko_services.elements.media.store_forward_base import SegmentWriter
from aiko_services.elements.media.store_forward_io import TextCodec
from aiko_services.main.store_forward.link_connection_null import (
    LinkConnectionNull, NullHub
)
from aiko_services.main.store_forward.store_forward_mqtt import (
    LinkSegment, StoreForwardLinkReceiver, StoreForwardMessageNull,
    parse_answer, segment_header, segment_topic
)
from aiko_services.tests.store_forward_link_helpers import (
    Cloud, SenderHarness, run_until
)

LINK_ID = "farm0"

class Answers:
    """Records each answer on the answer topic"""

    def __init__(self, hub_url):
        self.answers = []
        self.link = LinkConnectionNull(hub_url, "answers",
            topics=[f"aikotest/store_forward/{LINK_ID}/answer"],
            on_message=lambda topic, payload:
                self.answers.append(parse_answer(payload)))
        self.link.start()

@pytest.fixture
def link(tmp_path, monkeypatch):
    monkeypatch.setenv("AIKO_NAMESPACE", "aikotest")
    hub_name = f"test_{uuid.uuid4().hex[:8]}"
    hub_url = f"null://{hub_name}"
    outbox = tmp_path / "out"
    outbox.mkdir()
    farm = SenderHarness(outbox, StoreForwardMessageNull(hub_url, LINK_ID),
                         grace_time=2.0)
    cloud = Cloud(hub_url, LINK_ID)
    writer = SegmentWriter(str(outbox), "farm0", TextCodec(compress="gzip"),
                           str(tmp_path))
    yield farm, cloud, writer, NullHub.get(hub_name), hub_url
    farm.stop()
    cloud.stop()
    NullHub.remove(hub_name)

def write(writer, text):
    return writer.write({"text": text, "site": "s1"})[0]

def _states(farm, name):
    ids = [i for i, n in farm.sender.names.items() if n == name]
    return [event for i, event in farm.history if i in ids]

# --------------------------------------------------------------------------- #

def test_okay_each_segment_once_in_order(link):
    farm, cloud, writer, _, _ = link
    names = [write(writer, f"row,{i}\n") for i in range(3)]
    assert run_until(farm, cloud, lambda: len(farm.sent()) == 3)
    assert cloud.applied == [(n, f"row,{i}\n") for i, n in enumerate(names)]
    assert farm.waiting() == []
    assert cloud.reader.counters["applied"] == 3
    assert cloud.reader.in_flight is None

def test_drop_frame_gives_fail_timeout_then_the_next_segment(link):
    """A database that rolls back once: no commit, "fail timeout", the
    sending end sends again, then the next segment goes"""

    farm, cloud, writer, _, _ = link
    drops = {"count": 1}
    def database(frame):
        if drops["count"]:
            drops["count"] -= 1
            return False                     # DROP_FRAME
        return True
    cloud.database = database
    first, second = write(writer, "a\n"), write(writer, "b\n")
    assert run_until(farm, cloud, lambda: len(farm.sent()) == 2,
                     end_backoff=True)
    assert [name for name, _ in cloud.applied] == [first, second]
    assert "failed_timeout" in _states(farm, first)
    assert cloud.reader.counters["timeouts"] == 1

def test_segment_that_does_not_decode_gets_fail_decode(link):
    farm, cloud, writer, _, _ = link
    name = write(writer, "a\n")
    path = os.path.join(farm.outbox, name)
    with open(path, "wb") as file:          # same name, not gzip
        file.write(b"not a gzip segment")
    assert run_until(farm, cloud,
        lambda: "failed_decode" in _states(farm, name))
    assert farm.waiting() == [name] and cloud.applied == []
    assert cloud.reader.counters["rejected"] == 1

def test_copy_of_segment_in_flight_is_ignored(link):
    farm, cloud, writer, _, hub_url = link
    answers = Answers(hub_url)
    cloud.database = lambda frame: False     # hold it in flight
    name = write(writer, "a\n")
    assert run_until(farm, cloud, lambda: cloud.reader.in_flight is not None)
    flight = cloud.reader.in_flight
    cloud.receiver.segments.put(LinkSegment("0123456789ab", name,
                                            flight["sha256"], b"-"))
    cloud.step()
    assert cloud.reader.counters["duplicates"] == 1
    assert cloud.reader.counters["busy"] == 0
    assert all(answer[3] != "fail" or answer[4] != "busy"
               for answer in answers.answers)

def test_different_segment_while_in_flight_gets_fail_busy(link):
    farm, cloud, writer, _, hub_url = link
    answers = Answers(hub_url)
    cloud.database = lambda frame: False
    write(writer, "a\n")
    assert run_until(farm, cloud, lambda: cloud.reader.in_flight is not None)
    cloud.receiver.segments.put(LinkSegment("0123456789ab",
        "farm0_2026-01-01_00-00-00-000000_000099.csv.gz", "c" * 64, b"-"))
    assert run_until(farm, cloud, lambda: answers.answers, timeout=2.0)
    assert answers.answers[0][1:] == ("0123456789ab", "c" * 64, "fail", "busy")
    assert cloud.reader.counters["busy"] == 1

def test_lost_answer_gives_a_duplicate_that_is_applied_again(link):
    """No state at the receiving end: the consumer must be idempotent"""

    farm, cloud, writer, hub, _ = link
    hub.drop_next(cloud.receiver.answer_topic)
    name = write(writer, "a\n")
    assert run_until(farm, cloud, lambda: farm.sent() == [name],
                     end_backoff=True)
    assert cloud.applied == [(name, "a\n"), (name, "a\n")]
    assert "failed_timeout" in _states(farm, name)

def test_reader_counts_the_link_state(link):
    farm, cloud, writer, hub, _ = link
    cloud.step()
    assert cloud.reader.counters["link"] == "up"
    hub.set_up(False)
    time.sleep(0.1)
    cloud.step()
    assert cloud.reader.counters["link"] == "down"

# Receiver checks: a crafted segment message ------------------------------- #

@pytest.fixture
def receiver(monkeypatch):
    monkeypatch.setenv("AIKO_NAMESPACE", "aikotest")
    hub_name = f"test_{uuid.uuid4().hex[:8]}"
    hub_url = f"null://{hub_name}"
    receiver = StoreForwardLinkReceiver(hub_url, LINK_ID)
    receiver.start()
    answers = Answers(hub_url)
    sender = LinkConnectionNull(hub_url, "sender", topics=[])
    sender.start()
    def send(payload):
        """Publish one message and wait until the receiver has it"""
        count = receiver.metrics["received"]
        sender.publish(segment_topic(LINK_ID), payload)
        deadline = time.monotonic() + 2.0
        while receiver.metrics["received"] == count  \
                and time.monotonic() < deadline:
            time.sleep(0.01)
        time.sleep(0.05)                 # the answer, if any
    yield receiver, answers, send
    receiver.stop()
    NullHub.remove(hub_name)

NAME = "farm0_2026-01-01_00-00-00-000000_000001.csv"

def _message(data, name=NAME, size=None, sha256=None,
             protocol="store_forward:0", segment_id="0123456789ab"):
    sha256 = sha256 or hashlib.sha256(data).hexdigest()
    size = len(data) if size is None else size
    return segment_header(segment_id, name, size, sha256,
                          protocol).encode() + data

def test_good_segment_is_queued(receiver):
    receiver, answers, send = receiver
    send(_message(b"x"))
    segment = receiver.segments.get_nowait()
    assert (segment.name, segment.data) == (NAME, b"x")
    assert answers.answers == []

@pytest.mark.parametrize("arguments, reason", [
    ({"size": 5}, "size"),
    ({"sha256": "a" * 64}, "sha256"),
    ({"name": "../etc/passwd"}, "decode"),
    ({"protocol": "store_forward:1"}, "protocol")])
def test_bad_segment_gets_fail(receiver, arguments, reason):
    receiver, answers, send = receiver
    send(_message(b"x", **arguments))
    assert receiver.segments.qsize() == 0
    assert len(answers.answers) == 1
    protocol, segment_id, _, status, answer_reason = answers.answers[0]
    assert (protocol, segment_id, status, answer_reason) ==  \
        ("store_forward:0", "0123456789ab", "fail", reason)

@pytest.mark.parametrize("payload", [b"no header", b"(other a b)\nx",
    segment_header("BAD", NAME, 1, "a" * 64).encode() + b"x"])
def test_message_with_no_usable_id_is_dropped(receiver, payload):
    receiver, answers, send = receiver
    send(payload)
    assert receiver.metrics["dropped"] == 1
    assert answers.answers == [] and receiver.segments.qsize() == 0

def test_full_queue_gets_fail_busy(receiver):
    receiver, answers, send = receiver
    for i in range(5):                       # queue_size 4
        send(_message(b"x", segment_id=f"0123456789a{i}"))
    assert receiver.segments.qsize() == 4
    assert [a[3:] for a in answers.answers] == [("fail", "busy")]

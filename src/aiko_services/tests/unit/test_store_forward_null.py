# Usage
# ~~~~~
# pytest [-s] unit/test_store_forward_null.py
#
# Unit tests of the sending end of a StoreForward link with
# "store_state: producer" (MVP plan Y3.1, Y3.2 and Y3.4): the
# StoreForwardSender with the null transport (StoreForwardMessageNull),
# which is the MQTT transport over an in-process hub.  No network, no MQTT
# server and no event loop
#
# To Do
# ~~~~~
# - Add the receiving end when MVP plan Y4 exists

import os
import queue
import time
import uuid

import pytest

pytest.importorskip("paho.mqtt.client")

from aiko_services.main.store_forward.link_connection_null import (
    LinkConnectionNull, NullHub
)
from aiko_services.main.store_forward.store_forward_mqtt import (
    StoreForwardMessageNull, parse_answer, segment_header
)
from aiko_services.tests.store_forward_link_helpers import (
    Receiver, SenderHarness, write_file
)

LINK_ID = "edge01"

@pytest.fixture
def link(tmp_path):
    """A hub of its own, a sender and a receiver that answers okay"""

    hub_name = f"test_{uuid.uuid4().hex[:8]}"
    outbox = tmp_path / "out"
    outbox.mkdir()
    message = StoreForwardMessageNull(f"null://{hub_name}", LINK_ID)
    harness = SenderHarness(outbox, message, grace_time=1.0)
    receiver = Receiver(LinkConnectionNull, f"null://{hub_name}", LINK_ID)
    yield harness, receiver, NullHub.get(hub_name)
    harness.stop()
    receiver.stop()
    NullHub.remove(hub_name)

def _states(harness, name):
    """The events, in order, of each send of "name" """
    ids = [segment_id for segment_id, sent_name
           in harness.sender.names.items() if sent_name == name]
    return [event for segment_id, event in harness.history
            if segment_id in ids]

# --------------------------------------------------------------------------- #

def test_parse_answer():
    sha = "a" * 64
    assert parse_answer(f"(acknowledge store_forward:0 0123abcd {sha} okay)"
        .encode()) == ("store_forward:0", "0123abcd", sha, "okay", None)
    assert parse_answer(f"(acknowledge store_forward:0 0123abcd {sha} fail "
        "busy)") == ("store_forward:0", "0123abcd", sha, "fail", "busy")
    for bad in ["(acknowledge x)", f"(other store_forward:0 0123abcd {sha} "
                "okay)", f"(acknowledge store_forward:0 BAD {sha} okay)",
                f"(acknowledge store_forward:0 0123abcd {sha} maybe)", "((("]:
        with pytest.raises(ValueError):
            parse_answer(bad)

def test_segment_header():
    assert segment_header("0123abcd", "a.csv", 12, "b" * 64) ==  \
        f"(segment store_forward:0 0123abcd a.csv 12 {'b' * 64})\n"

def test_okay_moves_the_file_to_sent(link):
    harness, receiver, _ = link
    write_file(harness.outbox, "a.csv", "1,2\n")
    assert harness.run_until(lambda: harness.sent() == ["a.csv"])
    assert receiver.received == [("a.csv", b"1,2\n")]
    assert harness.waiting() == []
    states = _states(harness, "a.csv")
    assert states[:4] == ["queued", "hashing", "sending", "offered"]
    assert states[-1] == "acked"
    assert harness.sink.share["queue.depth"] == "0"

def test_okay_releases_the_next_file_at_once(link):
    """After "okay" the next file goes at the next scan, not after the
    grace_time of the acknowledged send"""

    harness, receiver, _ = link
    harness.sender.offer_timeout = 60.0
    for name in ["a.csv", "b.csv", "c.csv"]:
        write_file(harness.outbox, name, name)
    assert harness.run_until(lambda: len(harness.sent()) == 3, timeout=2.0)
    assert harness.sender.jobs == {} and harness.sender.offered_at == {}

def test_next_file_goes_at_the_first_scan_after_okay(link):
    """In order, a waiting file has its size checked while it waits"""

    harness, receiver, _ = link
    for name in ["a.csv", "b.csv", "c.csv"]:
        write_file(harness.outbox, name, name)
    scans = 0
    while len(harness.sent()) < 3 and scans < 20:
        harness.sender.scan()
        scans += 1
        deadline = time.monotonic() + 2.0       # the answer, with no scan
        while time.monotonic() < deadline and not harness.sender.jobs == {}:
            try:
                harness._apply(harness.events.get(timeout=0.05))
            except queue.Empty:
                pass
    assert harness.sent() == ["a.csv", "b.csv", "c.csv"]
    assert scans == 4         # a: two scans (the size check); b, c: one each

def test_one_in_flight_in_name_order(link):
    harness, receiver, _ = link
    for name in ["c.csv", "a.csv", "b.csv"]:
        write_file(harness.outbox, name, name)
    assert harness.run_until(lambda: len(harness.sent()) == 3)
    assert receiver.names() == ["a.csv", "b.csv", "c.csv"]

def test_a_failed_file_blocks_the_next_ones(link):
    harness, receiver, _ = link
    failures = {"a.csv": 2}
    def answer(fields, data):
        name = fields[2]
        if failures.get(name):
            failures[name] -= 1
            return "fail", "busy"
        return "okay", None
    receiver.answer = answer
    for name in ["a.csv", "b.csv", "c.csv"]:
        write_file(harness.outbox, name, name)
    assert harness.run_until(lambda: "a.csv" in harness.sender.retry_after)
    harness.pump(0.3)                       # a.csv backs off ...
    assert receiver.names() == ["a.csv"]    # ... and b.csv does not go
    assert harness.run_until(lambda: len(harness.sent()) == 3,
                             end_backoff=True)
    assert receiver.names() == ["a.csv", "a.csv", "a.csv", "b.csv", "c.csv"]
    assert "failed_busy" in _states(harness, "a.csv")
    assert harness.sender.metrics["failures"] == 2

def test_bad_sha256_answer_keeps_the_file(link):
    harness, receiver, _ = link
    receiver.answer = lambda fields, data: ("fail", "sha256")
    write_file(harness.outbox, "a.csv", "x")
    assert harness.run_until(lambda: "a.csv" in harness.sender.retry_after)
    assert "failed_sha256" in _states(harness, "a.csv")
    assert harness.waiting() == ["a.csv"] and harness.sent() == []
    assert harness.sender.retry_backoff["a.csv"] == 60.0

def test_no_answer_is_failed_timeout(link):
    harness, receiver, _ = link
    receiver.answer = lambda fields, data: None      # no answer
    write_file(harness.outbox, "a.csv", "x")
    assert harness.run_until(lambda: "a.csv" in harness.sender.retry_after)
    assert _states(harness, "a.csv")[-1] == "failed_timeout"
    assert harness.waiting() == ["a.csv"]
    receiver.answer = lambda fields, data: ("okay", None)
    harness.end_backoff()
    assert harness.run_until(lambda: harness.sent() == ["a.csv"])
    assert receiver.names() == ["a.csv", "a.csv"]    # a duplicate is normal

def test_late_okay_is_accepted(link):
    harness, receiver, hub = link
    held = []
    def answer(fields, data):
        held.append(fields)
        return None                                  # answer later
    receiver.answer = answer
    write_file(harness.outbox, "a.csv", "x")
    assert harness.run_until(lambda: "a.csv" in harness.sender.retry_after)
    harness.end_backoff()
    assert harness.run_until(lambda: len(held) == 2)  # the second send
    _, first_id, _, _, sha256 = held[0]
    receiver.link.publish(receiver.answer_topic,
        f"(acknowledge store_forward:0 {first_id} {sha256} okay)".encode())
    assert harness.run_until(lambda: harness.sent() == ["a.csv"])
    harness.pump(1.5)                     # the second send times out: no op
    assert harness.sent() == ["a.csv"] and harness.waiting() == []
    assert harness.sender.jobs == {}

def test_late_fail_is_ignored(link):
    harness, receiver, _ = link
    held = []
    receiver.answer = lambda fields, data: held.append(fields)
    write_file(harness.outbox, "a.csv", "x")
    write_file(harness.outbox, "b.csv", "y")
    assert harness.run_until(lambda: "a.csv" in harness.sender.retry_after)
    _, first_id, _, _, sha256 = held[0]
    receiver.answer = lambda fields, data: ("okay", None)
    harness.end_backoff()
    assert harness.run_until(lambda: harness.sent() == ["a.csv", "b.csv"])
    failures = harness.sender.metrics["failures"]
    receiver.link.publish(receiver.answer_topic,
        f"(acknowledge store_forward:0 {first_id} {sha256} fail busy)"
        .encode())
    harness.pump(0.3)
    assert harness.sender.metrics["failures"] == failures

def test_protocol_mismatch_keeps_the_file(link, tmp_path):
    harness, receiver, _ = link
    receiver.protocol = "store_forward:1"
    write_file(harness.outbox, "a.csv", "x")
    assert harness.run_until(lambda: "a.csv" in harness.sender.retry_after)
    assert "failed_protocol" in _states(harness, "a.csv")
    assert harness.waiting() == ["a.csv"]

def test_link_down_then_up(link):
    harness, receiver, hub = link
    hub.set_up(False)
    write_file(harness.outbox, "a.csv", "x")
    assert harness.run_until(lambda: "a.csv" in harness.sender.retry_after)
    assert "failed_link" in _states(harness, "a.csv")
    assert ("link_down", "disconnected") in harness.link_events
    hub.set_up(True)
    harness.end_backoff()
    assert harness.run_until(lambda: harness.sent() == ["a.csv"])
    assert ("link_up", "connected") in harness.link_events

def test_publish_not_confirmed(link):
    harness, receiver, hub = link
    hub.hold(True)                         # no PUBACK
    write_file(harness.outbox, "a.csv", "x")
    assert harness.run_until(lambda: "sending" in _states(harness, "a.csv"))
    hub.set_up(False)                      # the server stops: message lost
    assert harness.run_until(lambda: "a.csv" in harness.sender.retry_after)
    assert _states(harness, "a.csv")[-1] == "failed_link"
    hub.hold(False)
    hub.set_up(True)
    harness.end_backoff()
    assert harness.run_until(lambda: harness.sent() == ["a.csv"])
    assert receiver.names() == ["a.csv"]

def test_answer_lost_then_resend(link):
    harness, receiver, hub = link
    hub.drop_next(receiver.answer_topic)
    write_file(harness.outbox, "a.csv", "x")
    assert harness.run_until(lambda: "a.csv" in harness.sender.retry_after)
    assert _states(harness, "a.csv")[-1] == "failed_timeout"
    harness.end_backoff()
    assert harness.run_until(lambda: harness.sent() == ["a.csv"])
    assert receiver.names() == ["a.csv", "a.csv"]

def test_unordered_producer_sends_several(link):
    harness, receiver, _ = link
    harness.sender.one_in_flight = False   # "ordered": false
    receiver.answer = lambda fields, data: None
    for name in ["a.csv", "b.csv", "c.csv"]:
        write_file(harness.outbox, name, name)
    assert harness.run_until(lambda: len(receiver.names()) == 3, timeout=0.8)

def test_a_segment_above_max_payload_is_rejected(link):
    """It goes to .rejected/ at once, and the next segments go"""

    harness, receiver, _ = link
    harness.message.max_payload = 1000
    write_file(harness.outbox, "a.csv", "x" * 2000)
    write_file(harness.outbox, "b.csv", "b")
    assert harness.run_until(lambda: harness.sent() == ["b.csv"])
    assert receiver.names() == ["b.csv"]
    assert harness.waiting() == []
    assert os.listdir(os.path.join(harness.outbox, ".rejected")) == ["a.csv"]
    assert harness.sender.metrics["rejected_segments"] == 1
    assert "a.csv" not in harness.sender.retry_after

def test_store_state_is_checked(tmp_path):
    with pytest.raises(ValueError):
        SenderHarness(tmp_path, StoreForwardMessageNull("null://x", "x"),
            store_state="consumer")

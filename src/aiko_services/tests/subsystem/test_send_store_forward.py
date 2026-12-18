# Usage
# ~~~~~
# pytest [-s] subsystem/test_send_store_forward.py
#
# Test type: Subsystem, i.e a Pipeline and its PipelineElements together,
# see constitution "e_06_TestingStrategy" §4
#
# SendStoreForward (elements/media/store_forward_send.py) at the head of the
# graph of option (a), MVP plan Y3.0 and Y3.3 ...
#
#   ["(SendStoreForward FrameSource)", "(FrameSource FrameSink)"]
#
# with the null transport and a receiver that answers each segment.  The
# test checks that the outbox files go in name order and move to .sent/,
# that the Frames of FrameSource still reach FrameSink, that an exception in
# the sender does not stop the element thread or the Stream, that a
# stopped element thread starts again, and that a bad transport and
# link_url are refused
#
# Note: "aiko_services.elements.media" needs "opencv-python"
#
# To Do
# ~~~~~
# - The receiving end of MVP plan Y4 in place of Receiver

import os
import uuid

import pytest

pytest.importorskip("cv2",
    reason='"aiko_services.elements.media" needs the "opencv-python" package')
pytest.importorskip("paho.mqtt.client")

from aiko_services.elements.media.store_forward_send import (
    SendStoreForward, create_message
)
from aiko_services.main.store_forward.link_connection_null import (
    LinkConnectionNull, NullHub
)
from aiko_services.main.store_forward.store_forward_sender import (
    SENT_DIRECTORY, StoreForwardSender
)
from aiko_services.tests.elements import RESULTS, do_results_initialize
from aiko_services.tests.store_forward_link_helpers import (
    Receiver, write_file
)
from aiko_services.tests.unit import do_create_pipeline

LINK_ID = "edge01"

PIPELINE_DEFINITION = """{
  "version": 0, "name": "p_test", "runtime": "python",
  "graph": ["(SendStoreForward FrameSource)", "(FrameSource FrameSink)"],
  "elements": [
    { "name":   "SendStoreForward",
      "input":  [],
      "output": [],
      "parameters": {"outbox": "__OUTBOX__", "transport": "__TRANSPORT__",
                     "link_url": "__LINK_URL__", "link_id": "__LINK_ID__",
                     "outbox_period": 0.1, "grace_time": 2},
      "deploy": {"local": {"module": "aiko_services.elements.media.store_forward_send"}}
    },
    { "name":   "FrameSource",
      "input":  [],
      "output": [{"name": "frame", "type": "int"}],
      "parameters": {"rate": 50},
      "deploy": {"local": {"module": "aiko_services.tests.elements"}}
    },
    { "name":   "FrameSink",
      "input":  [{"name": "frame", "type": "int"}],
      "output": [],
      "parameters": {"frames_wanted": __FRAMES_WANTED__,
                     "watchdog_time": 20},
      "deploy": {"local": {"module": "aiko_services.tests.elements"}}
    }
  ]
}
"""

def _definition(outbox, hub_name, frames_wanted, transport="null",
                link_url=None):
    return PIPELINE_DEFINITION  \
        .replace("__OUTBOX__", str(outbox))  \
        .replace("__TRANSPORT__", transport)  \
        .replace("__LINK_URL__", link_url or f"null://{hub_name}")  \
        .replace("__LINK_ID__", LINK_ID)  \
        .replace("__FRAMES_WANTED__", str(frames_wanted))

@pytest.fixture
def hub(tmp_path, monkeypatch):
    """aiko.process.terminate() ends the event loop, but not the Streams:
    stop_stream() stops each SendStoreForward thread after the test"""

    started = []
    start_stream = SendStoreForward.start_stream
    def recorded_start_stream(self, stream, stream_id):
        started.append((self, stream, stream_id))
        return start_stream(self, stream, stream_id)
    monkeypatch.setattr(SendStoreForward, "start_stream",
                        recorded_start_stream)
    hub_name = f"test_{uuid.uuid4().hex[:8]}"
    receiver = Receiver(LinkConnectionNull, f"null://{hub_name}", LINK_ID)
    outbox = tmp_path / "out"
    outbox.mkdir()
    yield hub_name, receiver, outbox
    for element, stream, stream_id in started:
        element.stop_stream(stream, stream_id)
    receiver.stop()
    NullHub.remove(hub_name)

def test_send_store_forward_sends_the_outbox(hub):
    hub_name, receiver, outbox = hub
    for name in ["c.csv", "a.csv", "b.csv"]:
        write_file(outbox, name, name)
    do_results_initialize()
    do_create_pipeline(_definition(outbox, hub_name, frames_wanted=150),
        stream_id="1", frame_data=None)

    assert not RESULTS["watchdog"]
    assert len(RESULTS["delivered"]) >= 150      # the Stream kept going
    assert receiver.names() == ["a.csv", "b.csv", "c.csv"]
    assert sorted(os.listdir(outbox / SENT_DIRECTORY)) ==  \
        ["a.csv", "b.csv", "c.csv"]

def test_an_exception_in_the_sender_does_not_stop_it(hub, monkeypatch):
    hub_name, receiver, outbox = hub
    write_file(outbox, "a.csv", "a")
    scan = StoreForwardSender.scan
    calls = {"count": 0}
    def failing_scan(self):
        calls["count"] += 1
        if calls["count"] <= 2:
            raise RuntimeError("deliberate exception in scan()")
        return scan(self)
    monkeypatch.setattr(StoreForwardSender, "scan", failing_scan)
    do_results_initialize()
    do_create_pipeline(_definition(outbox, hub_name, frames_wanted=200),
        stream_id="1", frame_data=None)

    assert calls["count"] > 2
    assert not RESULTS["watchdog"] and len(RESULTS["delivered"]) >= 200
    assert receiver.names() == ["a.csv"]
    assert os.listdir(outbox / SENT_DIRECTORY) == ["a.csv"]

def test_a_stopped_sender_thread_starts_again(hub, monkeypatch):
    """A SystemExit ends the element thread with no log line from the
    threading module: the supervisor timer starts it again (MVP plan Y6)"""

    import aiko_services.elements.media.store_forward_send as module
    monkeypatch.setattr(module, "_SUPERVISE_PERIOD", 0.2)
    hub_name, receiver, outbox = hub
    write_file(outbox, "a.csv", "a")
    scan = StoreForwardSender.scan
    calls = {"count": 0}
    def exiting_scan(self):
        calls["count"] += 1
        if calls["count"] == 1:
            raise SystemExit("deliberate SystemExit in scan()")
        return scan(self)
    monkeypatch.setattr(StoreForwardSender, "scan", exiting_scan)
    do_results_initialize()
    do_create_pipeline(_definition(outbox, hub_name, frames_wanted=200),
        stream_id="1", frame_data=None)

    assert calls["count"] > 1
    assert not RESULTS["watchdog"] and len(RESULTS["delivered"]) >= 200
    assert receiver.names() == ["a.csv"]
    assert os.listdir(outbox / SENT_DIRECTORY) == ["a.csv"]

@pytest.mark.parametrize("transport, link_url, link_id", [
    ("mqtt", "null://hub", LINK_ID), ("null", "mqtt://host", LINK_ID),
    ("http", "mqtt://host", LINK_ID), ("smtp", "smtp://host", LINK_ID),
    ("null", "null://hub", ""), ("http", "http://host:1", LINK_ID)])
def test_a_bad_transport_is_refused(tmp_path, transport, link_url, link_id):
    """start_stream() returns ERROR for each of these (http: no inbox)"""
    with pytest.raises(ValueError):
        create_message(transport, link_url, link_id, str(tmp_path))

# Usage
# ~~~~~
# pytest [-s] subsystem/test_read_store_forward_link.py
#
# Test type: Subsystem, i.e a Pipeline and its PipelineElements together,
# see constitution "e_06_TestingStrategy" §4
#
# The receiving end of a StoreForward link with "store_state: producer"
# (MVP plan Y4.2, Y4.3), in a real Pipeline ...
#
#   ["(TextReadStoreForward MockDatabase CommitStoreForward)"]
#
# with "data_sources" "(store_forward://LINK_ID)" on the null transport.
# The sending end (StoreForwardSender and StoreForwardMessageNull) runs on
# a thread of the test.  The test stops the Process when each segment is
# in the outbox ".sent/", that is, after each "okay"
#
# Note: "aiko_services.elements.media" needs "opencv-python"
#
# To Do
# ~~~~~
# - None, yet !

import threading
import time
import uuid

import pytest

pytest.importorskip("cv2",
    reason='"aiko_services.elements.media" needs the "opencv-python" package')
pytest.importorskip("paho.mqtt.client")

import aiko_services as aiko
from aiko_services.elements.media.store_forward_base import (
    ReadStoreForward, SegmentWriter
)
from aiko_services.elements.media.store_forward_io import TextCodec
from aiko_services.main.store_forward.link_connection_null import NullHub
from aiko_services.main.store_forward.store_forward_mqtt import (
    StoreForwardMessageNull
)
from aiko_services.tests.elements import RESULTS, do_results_initialize
from aiko_services.tests.store_forward_link_helpers import SenderHarness
from aiko_services.tests.unit import do_create_pipeline

LINK_ID = "farm0"

PIPELINE_DEFINITION = """{
  "version": 0, "name": "p_test", "runtime": "python",
  "graph": ["(TextReadStoreForward MockDatabase CommitStoreForward)"],
  "elements": [
    { "name":   "TextReadStoreForward",
      "input":  [{"name": "text", "type": "str"},
                 {"name": "segment", "type": "str"}],
      "output": [{"name": "text", "type": "str"},
                 {"name": "segment", "type": "str"}],
      "parameters": {"data_sources": "(store_forward://__LINK_ID__)",
                     "store_state": "producer", "link_url": "__LINK_URL__",
                     "compress": "gzip", "rate": 20,
                     "commit_timeout": __COMMIT_TIMEOUT__},
      "deploy": {"local": {"module": "aiko_services.elements.media.store_forward_io"}}
    },
    { "name":   "MockDatabase",
      "input":  [{"name": "text", "type": "str"}],
      "output": [],
      "parameters": {"drop_first": __DROP_FIRST__, "watchdog_time": 20},
      "deploy": {"local": {"module": "aiko_services.tests.elements"}}
    },
    { "name":   "CommitStoreForward",
      "input":  [{"name": "segment", "type": "str"}],
      "output": [],
      "deploy": {"local": {"module": "aiko_services.elements.media.store_forward_base"}}
    }
  ]
}
"""

@pytest.fixture
def link(tmp_path, monkeypatch):
    """The sending end on a thread, and a hub of its own.  The fixture
    stops each reader that the terminated Process left running"""

    readers = []
    make_link_reader = ReadStoreForward._make_link_reader
    def recorded(self, stream, link_id):
        reader = make_link_reader(self, stream, link_id)
        readers.append(reader)
        return reader
    monkeypatch.setattr(ReadStoreForward, "_make_link_reader", recorded)

    hub_name = f"test_{uuid.uuid4().hex[:8]}"
    hub_url = f"null://{hub_name}"
    outbox = tmp_path / "out"
    outbox.mkdir()
    farm = SenderHarness(outbox, StoreForwardMessageNull(hub_url, LINK_ID),
                         grace_time=3.0)
    writer = SegmentWriter(str(outbox), "farm0", TextCodec(compress="gzip"),
                           str(tmp_path))
    state = {"farm": farm, "writer": writer, "hub_url": hub_url,
             "stop": threading.Event()}
    yield state
    state["stop"].set()
    for reader in readers:
        reader.stop()
    farm.stop()
    NullHub.remove(hub_name)

def _run(state, files, commit_timeout=2.0, drop_first=0):
    farm = state["farm"]
    names = [state["writer"].write({"text": text})[0] for text in files]
    def farm_thread():
        while not state["stop"].is_set():
            farm.end_backoff()
            farm.pump(0.05)
            if len(farm.sent()) == len(names):
                aiko.process.terminate()
                return
    threading.Thread(target=farm_thread, daemon=True).start()
    definition = PIPELINE_DEFINITION  \
        .replace("__LINK_ID__", LINK_ID)  \
        .replace("__LINK_URL__", state["hub_url"])  \
        .replace("__COMMIT_TIMEOUT__", str(commit_timeout))  \
        .replace("__DROP_FIRST__", str(drop_first))
    do_results_initialize()
    time_start = time.monotonic()
    do_create_pipeline(definition, stream_id="1", frame_data=None)
    return names, time.monotonic() - time_start

def test_segments_applied_in_order_and_acknowledged(link):
    files = [f"row,{i}\n" for i in range(5)]
    names, _ = _run(link, files)
    assert not RESULTS["watchdog"]
    assert RESULTS["database"]["applied"] == files
    assert link["farm"].sent() == sorted(names)
    assert link["farm"].waiting() == []

def test_drop_frame_then_fail_timeout_then_applied(link):
    """A database rollback (DROP_FRAME): no "okay", "fail timeout" after
    commit_timeout, the sending end sends again, and the Stream goes on"""

    files = ["a\n", "b\n"]
    names, elapsed = _run(link, files, commit_timeout=0.5, drop_first=1)
    assert not RESULTS["watchdog"]
    assert RESULTS["database"] == {"applied": files, "dropped": 1}
    assert link["farm"].sent() == sorted(names)
    states = [event for _, event in link["farm"].history]
    assert "failed_timeout" in states

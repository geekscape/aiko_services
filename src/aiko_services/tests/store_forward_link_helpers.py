# Shared helpers for the StoreForward link transport tests
# ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
# SenderHarness plays the owner of a StoreForwardSender and a
# StoreForwardMessage, as SendStoreForward does: the transport posts its
# events and commands to a queue, and one thread (the test) applies them.
# Receiver plays the receiving end of a link: it answers each segment with
# a function that the test chooses.  Cloud is the real receiving end
# (StoreForwardLinkReceiver and LinkSegmentReader) with a database function
# in place of the elements between ReadStoreForward and CommitStoreForward.  Both work with the MQTT and the null
# link, because the two links have one interface
#
# To Do
# ~~~~~
# - Replace Receiver with the receiving end of MVP plan Y4.1

import hashlib
import logging
import os
import queue
import time

from aiko_services.main.utilities import parse
from aiko_services.main.store_forward.store_forward_message import (
    LINK_ID, STORE_FORWARD_EVENTS
)
from aiko_services.elements.media.store_forward_base import (
    LinkSegmentReader
)
from aiko_services.elements.media.store_forward_io import TextCodec
from aiko_services.main.store_forward.store_forward_mqtt import (
    PROTOCOL_ID, StoreForwardLinkReceiver, answer_topic, segment_topic
)
from aiko_services.main.store_forward.store_forward_sender import (
    SENT_DIRECTORY, StoreForwardSender
)

_LOGGER = logging.getLogger("store_forward_link_test")

class DictSink:
    def __init__(self):
        self.share = {}
        self.history = []          # (segment_id, state) in order

    def update(self, key, value):
        self.share[key] = value
        if key.startswith("store_forwards."):
            self.history.append((key.split(".", 1)[1], value))

    def remove(self, key):
        self.share.pop(key, None)

class SenderHarness:
    def __init__(self, outbox, message, grace_time=5.0, **options):
        self.outbox = str(outbox)
        self.message = message
        self.sink = DictSink()
        self.events = queue.Queue()
        self.link_events = []
        options.setdefault("store_state", "producer")
        self.sender = StoreForwardSender(self.sink, _LOGGER, message,
            self.outbox, offer_timeout=grace_time,
            offer_timeout_event="failed_timeout", **options)
        self.history = self.sink.history
        message.start(self._on_command, self._on_event)

    def _on_command(self, payload):
        self.events.put(("command", payload))
        return "accepted"

    def _on_event(self, segment_id, event, detail):
        self.events.put(("event", segment_id, event, detail))

    def pump(self, seconds=0.0):
        """Apply the queued events and commands, then scan the outbox"""

        deadline = time.monotonic() + seconds
        while True:
            try:
                item = self.events.get(timeout=0.02)
            except queue.Empty:
                item = None
            if item:
                self._apply(item)
            elif time.monotonic() >= deadline:
                break
        self.sender.scan()

    def _apply(self, item):
        if item[0] == "command":
            command, arguments = parse(item[1])
            assert command == "acknowledge"
            self.sender.acknowledge(*arguments)
            return
        _, segment_id, event, detail = item
        if segment_id == LINK_ID:
            self.link_events.append((event, detail))
        elif event in STORE_FORWARD_EVENTS:
            self.sender.store_forward_event(segment_id, event, detail)

    def run_until(self, condition, timeout=10.0, scan_period=0.05,
                  end_backoff=False):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if end_backoff:
                self.end_backoff()
            self.pump(scan_period)
            if condition():
                return True
        return False

    def end_backoff(self):
        for name in list(self.sender.retry_after):
            self.sender.retry_after[name] = 0

    def sent(self):
        return sorted(os.listdir(os.path.join(self.outbox, SENT_DIRECTORY)))

    def waiting(self):
        return sorted(name for name in os.listdir(self.outbox)
                      if not name.startswith("."))

    def stop(self):
        self.message.stop()

class Receiver:
    """The receiving end: answer(header_fields, data) -> (status, reason)"""

    def __init__(self, link_class, link_url, link_id, answer=None,
                 protocol=PROTOCOL_ID, **link_options):
        self.link_id = link_id
        self.protocol = protocol
        self.answer = answer or (lambda fields, data: ("okay", None))
        self.received = []        # (name, data)
        self.segment_topic = segment_topic(link_id)
        self.answer_topic = answer_topic(link_id)
        self.link = link_class(link_url, f"{link_id}_receiver",
            topics=[self.segment_topic], on_message=self._on_message,
            **link_options)
        self.link.start()

    def _on_message(self, topic, payload):
        header, _, data = payload.partition(b"\n")
        _, fields = parse(header.decode("utf-8"))
        protocol, segment_id, name, size, sha256 = fields
        self.received.append((name, data))
        result = self.answer(fields, data)
        if result is None:
            return                # no answer: the answer is lost
        status, reason = result
        if protocol != self.protocol:
            status, reason = "fail", "protocol"
        if status == "okay" and hashlib.sha256(data).hexdigest() != sha256:
            status, reason = "fail", "sha256"
        tail = "okay" if status == "okay" else f"fail {reason}"
        self.link.publish(self.answer_topic,
            f"(acknowledge {self.protocol} {segment_id} {sha256} {tail})"
            .encode("utf-8"))

    def names(self):
        return [name for name, _ in self.received]

    def stop(self):
        self.link.stop()

class Cloud:
    """The receiving end: the reader, and a database that applies frames.
    database(frame) returns True to commit, False for a DROP_FRAME"""

    def __init__(self, link_url, link_id, commit_timeout=0.5, database=None,
                 **link_options):
        self.receiver = StoreForwardLinkReceiver(link_url, link_id,
                                                 link_options=link_options)
        self.receiver.start()
        self.reader = LinkSegmentReader(self.receiver,
            TextCodec(compress="gzip"), commit_timeout=commit_timeout)
        self.applied = []          # (segment name, text) for each commit
        self.database = database or (lambda frame: True)

    def step(self):
        result = self.reader.poll()
        if result:
            name, frames = result
            for frame in frames:
                if self.database(frame):
                    self.applied.append((name, frame["text"]))
                    self.reader.commit(name)

    def stop(self):
        self.reader.stop()

def run_until(farm, cloud, condition, timeout=10.0, end_backoff=False):
    """Run the sending end and the receiving end until condition()"""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if end_backoff:
            farm.end_backoff()
        farm.pump(0.02)
        cloud.step()
        if condition():
            return True
    return False

def write_file(directory, name, text):
    path = os.path.join(str(directory), name)
    with open(path, "w") as file:
        file.write(text)
    return path

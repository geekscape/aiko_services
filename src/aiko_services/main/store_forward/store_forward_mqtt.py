# Aiko Services: StoreForward MQTT message layer, both ends of a link
# ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
# StoreForwardMessageMQTTClient implements StoreForwardMessage
# (store_forward_message.py) for the sending end of a link with
# "store_state: producer" (MVP plan section 3.4, Y3.1).  It publishes each
# segment as one MQTT message on its own link connection
# (link_connection_mqtt.py), and it receives the answers on that connection.
# The receiving end needs no inbound port at the sending end ...
#
#   NAMESPACE/store_forward/LINK_ID/segment    sending end -> receiving end
#       (segment PROTOCOL SEGMENT_ID NAME SIZE SHA256)\n<the bytes>
#   NAMESPACE/store_forward/LINK_ID/answer     receiving end -> sending end
#       (acknowledge PROTOCOL SEGMENT_ID SHA256 okay)
#       (acknowledge PROTOCOL SEGMENT_ID SHA256 fail REASON)
#
# PROTOCOL is "store_forward:0", the last part of the protocol of the
# SegmentStoreForward Actor.  Each end compares it with its own (DY11).
#
# Events for each segment, as on each transport ...
#   hashing, sending (detail: sha256), offered (the MQTT server confirmed
#   the publish, detail: sha256), failed_link (not connected, queue full or
#   publish not confirmed), failed_<REASON> (a "fail" answer),
#   failed_protocol, cancelled, and failed_size for a segment whose message
#   is larger than "max_payload" (not sent: the MQTT server would close the
#   connection).
# An "okay" answer calls on_command("(acknowledge SEGMENT_ID SHA256 okay)"),
# so the owner's acknowledge() gives "acked".  This transport never gives
# "done": "done" moves a segment to .sent/ with no answer.  No answer
# before "grace_time" is "failed_timeout", given by the owner's sender.
# A "fail" answer counts only for a segment in flight: a late "fail" for an
# earlier send is ignored.  A late "okay" is accepted (MVP plan 3.4).
#
# Link events: "-" link_up / link_down, with the reason of the link.
#
# "max_payload" (bytes) is the largest message: the header, the segment
# and the topic.  The default is below the mosquitto 2.1 default
# "max_packet_size" of 2,000,000 bytes.  A larger value needs the same
# change to the MQTT server configuration.  A writer keeps each segment
# below it with "max_segment_bytes" (DY2).
#
# StoreForwardMessageNull is the same transport over the null link
# (link_connection_null.py, DY9).
#
# StoreForwardLinkReceiver is the receiving end (MVP plan Y4.1).  It
# subscribes to the segment topic.  On the link thread it checks each
# segment: PROTOCOL ("fail protocol", with its own PROTOCOL in the answer),
# the NAME ("fail decode"), SIZE ("fail size") and SHA256 ("fail sha256").
# It answers each of these failures at once.  It puts each good segment on
# a bounded queue for its owner (a full queue: "fail busy").  The owner
# calls answer() with "okay" or "fail REASON".  A message with no usable
# SEGMENT_ID or SHA256 cannot be answered: it is logged and dropped, and
# the sending end times out.
#
# To Do
# ~~~~~
# - Segments larger than one MQTT message (DY2: not in the MVP)

import hashlib
import logging
import queue
import threading
from typing import NamedTuple

from aiko_services.main.utilities import get_namespace, parse
from aiko_services.main.store_forward.link_connection_mqtt import (
    LinkConnectionMQTT
)
from aiko_services.main.store_forward.link_connection_null import (
    LinkConnectionNull
)
from aiko_services.main.store_forward.store_forward_message import (
    JOB_QUEUE_SIZE, LINK_ID, StoreForwardMessage, SendJob, sha256_file,
    try_put, valid_segment_id, valid_segment_name, valid_sha256
)
from aiko_services.main.store_forward.store_forward import PROTOCOL

__all__ = [
    "ANSWER_REASONS", "DEFAULT_MAX_PAYLOAD", "PROTOCOL_ID",
    "LinkSegment", "StoreForwardLinkReceiver",
    "StoreForwardMessageMQTTClient", "StoreForwardMessageNull",
    "answer_topic", "link_class_for", "parse_answer", "parse_segment",
    "segment_header", "segment_topic"
]

PROTOCOL_ID = PROTOCOL.rsplit("/", 1)[-1]   # "store_forward:0"
ANSWER_REASONS = ("protocol", "size", "sha256", "decode", "busy", "timeout")
DEFAULT_MAX_PAYLOAD = 1900000    # bytes, below the mosquitto 2.1 default
_LOGGER = logging.getLogger(__name__)

def segment_topic(link_id, namespace=None):
    return f"{namespace or get_namespace()}/store_forward/{link_id}/segment"

def answer_topic(link_id, namespace=None):
    return f"{namespace or get_namespace()}/store_forward/{link_id}/answer"

def segment_header(segment_id, name, size, sha256, protocol=PROTOCOL_ID):
    return f"(segment {protocol} {segment_id} {name} {size} {sha256})\n"

_HEADER_LIMIT = 1024             # bytes: the segment header line

def parse_segment(payload):
    """Returns (protocol, segment_id, name, size, sha256, data).
    Raises ValueError for a payload with no segment header"""

    header, newline, data = bytes(payload).partition(b"\n")
    if not newline or len(header) > _HEADER_LIMIT:
        raise ValueError("no segment header line")
    try:
        command, arguments = parse(header.decode("utf-8"))
    except Exception as error:      # the parser raises on odd tokens
        raise ValueError(f"segment header not parsed: {error}")
    if command != "segment" or not isinstance(arguments, list)  \
            or len(arguments) != 5  \
            or not all(isinstance(argument, str) for argument in arguments):
        raise ValueError(f"not a segment header: {header[:80]!r}")
    protocol, segment_id, name, size, sha256 = arguments
    try:
        size = int(size)
    except ValueError:
        raise ValueError(f"segment size {size!r} is not a number")
    return protocol, segment_id, name, size, sha256, data

def parse_answer(payload):
    """Returns (protocol, segment_id, sha256, status, reason).
    Raises ValueError for a payload that is not an answer"""

    try:
        text = payload.decode("utf-8") if isinstance(payload, bytes)  \
            else str(payload)
        command, arguments = parse(text.strip())
    except Exception as error:      # the parser raises on odd tokens
        raise ValueError(f"answer not parsed: {error}")
    if command != "acknowledge" or not isinstance(arguments, list)  \
            or len(arguments) not in (4, 5)  \
            or not all(isinstance(argument, str) for argument in arguments):
        raise ValueError(f"not an answer: {text[:80]!r}")
    protocol, segment_id, sha256, status = arguments[:4]
    reason = arguments[4] if len(arguments) == 5 else None
    if status not in ("okay", "fail"):
        raise ValueError(f"answer status {status!r} is not okay or fail")
    if not valid_segment_id(segment_id) or not valid_sha256(sha256):
        raise ValueError(f"answer has a bad id or sha256: {text[:80]!r}")
    return protocol, segment_id, sha256, status, reason

# --------------------------------------------------------------------------- #

class StoreForwardMessageMQTTClient(StoreForwardMessage):
    role = "edge"
    SCHEME = "mqtt"
    LINK_CLASS = LinkConnectionMQTT

    def __init__(self, link_url, link_id, namespace=None,
        job_queue_size=JOB_QUEUE_SIZE, max_payload=DEFAULT_MAX_PAYLOAD,
        link_options=None, logger=None):

        if not str(link_url).startswith(f"{self.SCHEME}://"):
            raise ValueError(f'link_url must start with "{self.SCHEME}://"')
        self.link_url = link_url
        self.link_id = str(link_id)
        self.namespace = namespace or get_namespace()
        self.segment_topic = segment_topic(self.link_id, self.namespace)
        self.answer_topic = answer_topic(self.link_id, self.namespace)
        self.max_payload = int(max_payload)
        self.logger = logger if logger else _LOGGER
        self._link_options = dict(link_options or {})
        self._jobs = queue.Queue(maxsize=job_queue_size)
        self._lock = threading.Lock()
        self._in_flight = {}       # segment_id -> sha256, until answered
        self._on_command = None
        self._on_event = None
        self._stop = threading.Event()
        self._worker = None
        self.link = None

    # StoreForwardMessage --------------------------------------------------- #

    def start(self, on_command, on_event) -> str:
        self._on_command = on_command
        self._on_event = on_event
        self.link = self.LINK_CLASS(self.link_url, self.link_id,
            topics=[self.answer_topic], on_message=self._on_message,
            on_published=self._on_published, logger=self.logger,
            **self._link_options)
        self.link.connection.add_handler(self._link_state)
        self._stop.clear()
        self._worker = threading.Thread(target=self._job_worker, daemon=True,
            name=f"aiko_store_forward_{self.SCHEME}_{self.link_id}")
        self._worker.start()
        self.link.start()
        return f"{self.SCHEME} {self.link.info} {self.segment_topic}"

    def stop(self) -> None:
        self._stop.set()
        if self.link:
            self.link.stop()
        if self._worker and self._worker is not threading.current_thread():
            self._worker.join(5.0)

    def send_segment(self, job: SendJob) -> bool:
        return try_put(self._jobs, job)

    def fetch_segment(self, job) -> bool:
        return False                 # the sending end fetches nothing

    def send_command(self, payload: str) -> bool:
        return False                 # the sending end sends only segments

    def cancel(self, segment_id: str) -> None:
        with self._lock:
            self._in_flight.pop(segment_id, None)

    def link_status(self) -> dict:
        return self.link.status() if self.link else {}

    # Threads --------------------------------------------------------------- #

    def _event(self, segment_id, event, detail=""):
        if self._on_event:
            self._on_event(segment_id, event, str(detail))

    def _job_worker(self):
        while not self._stop.is_set():
            try:
                job = self._jobs.get(timeout=0.5)
            except queue.Empty:
                continue
            try:
                self._send(job)
            except Exception as error:   # never stop the worker
                self.logger.error(f"store_forward {job.segment_id} "
                    f"{job.name}: send failed: {error}")
                self._event(job.segment_id, "failed_link", "exception")

    def _send(self, job: SendJob):
        if job.cancel.is_set():
            return self._event(job.segment_id, "cancelled")
        self._event(job.segment_id, "hashing")
        try:
            with open(job.path, "rb") as file:
                data = file.read()
            sha256 = sha256_file(job.path)
        except OSError as error:
            self.logger.warning(f"store_forward {job.segment_id} "
                f"{job.name}: not read: {error}")
            return self._event(job.segment_id, "failed_link", "read")
        if len(data) != job.size:         # changed since the outbox scan
            return self._event(job.segment_id, "failed_link", "changed")
        payload = segment_header(job.segment_id, job.name, len(data),
            sha256).encode("utf-8") + data
        if len(payload) + len(self.segment_topic) > self.max_payload:
            self.logger.error(f"store_forward {job.segment_id} {job.name}: "
                f"{len(payload)} B is larger than max_payload "
                f"{self.max_payload} B: not sent")
            return self._event(job.segment_id, "failed_size", "max_payload")
        with self._lock:
            self._in_flight[job.segment_id] = sha256
        self._event(job.segment_id, "sending", sha256)
        if not self.link.publish(self.segment_topic, payload,
                                 token=job.segment_id):
            with self._lock:
                self._in_flight.pop(job.segment_id, None)
            self._event(job.segment_id, "failed_link",
                self.link.reason or "queue_full")

    def _on_published(self, segment_id, published):   # link thread
        with self._lock:
            sha256 = self._in_flight.get(segment_id)
            if not published:
                self._in_flight.pop(segment_id, None)
        if sha256 is None:
            return                         # cancelled or answered already
        if published:
            self._event(segment_id, "offered", sha256)
        else:
            self._event(segment_id, "failed_link", "unconfirmed")

    def _on_message(self, topic, payload):              # link thread
        if topic != self.answer_topic:
            return
        try:
            protocol, segment_id, sha256, status, reason =  \
                parse_answer(payload)
        except ValueError as error:
            self.logger.warning(f"store_forward answer ignored: {error}")
            return
        with self._lock:
            in_flight = segment_id in self._in_flight
            self._in_flight.pop(segment_id, None)
        if protocol != PROTOCOL_ID:
            self.logger.error(f"store_forward {segment_id}: protocol "
                f"{protocol} at the receiving end, {PROTOCOL_ID} here")
            if in_flight:
                self._event(segment_id, "failed_protocol", protocol)
            return
        if status == "okay":
            if self._on_command:      # a late "okay" is accepted too
                self._on_command(f"(acknowledge {segment_id} {sha256} okay)")
            return
        if not in_flight:
            self.logger.info(f"store_forward {segment_id}: late fail "
                f"{reason} ignored")
            return
        reason = reason if reason in ANSWER_REASONS else "answer"
        self._event(segment_id, f"failed_{reason}", "answer")

    def _link_state(self, connection, state):
        if self.link is None:
            return
        if self.link.is_connected():
            self._event(LINK_ID, "link_up", "connected")
        else:
            self._event(LINK_ID, "link_down", self.link.reason or "none")

# --------------------------------------------------------------------------- #

class StoreForwardMessageNull(StoreForwardMessageMQTTClient):
    """The same transport over the in-process null link (DY9)"""

    SCHEME = "null"
    LINK_CLASS = LinkConnectionNull

# --------------------------------------------------------------------------- #

def link_class_for(link_url):
    """The link connection class for "mqtt://" or "null://".
    Raises ValueError for another scheme"""

    if str(link_url).startswith("mqtt://"):
        return LinkConnectionMQTT
    if str(link_url).startswith("null://"):
        return LinkConnectionNull
    raise ValueError(f'link_url "{link_url}" must start with "mqtt://" '
                     'or "null://"')

class LinkSegment(NamedTuple):
    segment_id: str
    name: str
    sha256: str
    data: bytes

class StoreForwardLinkReceiver:
    """The receiving end of a StoreForward link (MVP plan Y4.1)"""

    def __init__(self, link_url, link_id, namespace=None, queue_size=4,
                 link_options=None, logger=None):
        self.link_url = link_url
        self.link_id = str(link_id)
        self.namespace = namespace or get_namespace()
        self.segment_topic = segment_topic(self.link_id, self.namespace)
        self.answer_topic = answer_topic(self.link_id, self.namespace)
        self.logger = logger if logger else _LOGGER
        self.segments = queue.Queue(maxsize=queue_size)  # LinkSegment
        self.metrics = {"received": 0, "answered": 0, "answer_refused": 0,
                        "dropped": 0, "failed": 0}
        self._link_class = link_class_for(link_url)
        self._link_options = dict(link_options or {})
        self.link = None

    def start(self) -> str:
        self.link = self._link_class(self.link_url, f"{self.link_id}_receiver",
            topics=[self.segment_topic], on_message=self._on_message,
            logger=self.logger, **self._link_options)
        self.link.start()
        return f"{self.link.info} {self.segment_topic}"

    def stop(self) -> None:
        if self.link:
            self.link.stop()

    def is_connected(self) -> bool:
        return bool(self.link and self.link.is_connected())

    def answer(self, segment_id, sha256, status, reason=None) -> bool:
        """Publish "okay" or "fail REASON".  False when the link refused it:
        then the sending end times out and sends again"""

        tail = "okay" if status == "okay" else f"fail {reason}"
        payload = f"(acknowledge {PROTOCOL_ID} {segment_id} {sha256} {tail})"
        if self.link and self.link.publish(self.answer_topic,
                                           payload.encode("utf-8")):
            self.metrics["answered"] += 1
            return True
        self.metrics["answer_refused"] += 1
        self.logger.warning(f"store_forward {segment_id}: answer {tail} not "
            f"sent: link {getattr(self.link, 'reason', None) or 'refused'}")
        return False

    def _fail(self, segment_id, sha256, reason, diagnostic):
        self.metrics["failed"] += 1
        self.logger.warning(f"store_forward {segment_id}: fail {reason}: "
                            f"{diagnostic}")
        self.answer(segment_id, sha256, "fail", reason)

    def _on_message(self, topic, payload):              # link thread
        if topic != self.segment_topic:
            return
        self.metrics["received"] += 1
        try:
            protocol, segment_id, name, size, sha256, data =  \
                parse_segment(payload)
        except ValueError as error:
            self.metrics["dropped"] += 1
            return self.logger.warning(
                f"store_forward segment dropped, no answer: {error}")
        if not valid_segment_id(segment_id) or not valid_sha256(sha256):
            self.metrics["dropped"] += 1
            return self.logger.warning(f"store_forward segment dropped, no "
                f"answer: bad id {segment_id[:16]!r} or sha256")
        if protocol != PROTOCOL_ID:
            self.logger.error(f"store_forward {segment_id}: protocol "
                f"{protocol} at the sending end, {PROTOCOL_ID} here")
            return self._fail(segment_id, sha256, "protocol", protocol)
        if not valid_segment_name(name):
            return self._fail(segment_id, sha256, "decode", f"name {name!r}")
        if size != len(data):
            return self._fail(segment_id, sha256, "size",
                              f"{name}: {len(data)} B, header {size} B")
        if hashlib.sha256(data).hexdigest() != sha256:
            return self._fail(segment_id, sha256, "sha256", name)
        try:
            self.segments.put_nowait(LinkSegment(segment_id, name, sha256,
                                                 data))
        except queue.Full:
            self._fail(segment_id, sha256, "busy", f"{name}: queue full")

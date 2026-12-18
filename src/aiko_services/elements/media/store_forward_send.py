# Aiko Services: SendStoreForward, a PipelineElement that sends an outbox
# ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
# SendStoreForward sends the segments that a WriteStoreForward element (for
# example TextWriteStoreForward) puts in an outbox, with no
# SegmentStoreForward Actor and no second process (MVP plan Y3.3, DY5).
# It is the head of a first sub-graph that refers to the head of the
# application graph (lead's option (a), MVP plan Y3.0) ...
#
#   "graph": ["(SendStoreForward ReadCSVFile)",
#             "(ReadCSVFile TextWriteStoreForward CommitCSVOffsets)"]
#
# Its thread runs a StoreForwardSender (store_forward_sender.py): the same
# store layout, states, retry, back-off, .sent/ and queue.alert as the
# Actor.  The thread starts at start_stream() and stops at stop_stream().
# It catches and logs each exception, and it never stops the Stream.  A
# timer on the event loop checks the thread every _SUPERVISE_PERIOD
# seconds.  A thread that stopped (for example a SystemExit) is logged at
# ERROR, counted in "metrics.thread_restarts" and started again (MVP plan Y6).
# process_frame() passes each Frame on with no change.
#
# parameter: "outbox"            the directory that the writer fills
# parameter: "transport"         "mqtt" (the default), "null" or "http"
# parameter: "link_url"          its scheme must agree with "transport" ...
#     mqtt://[USER@]HOST[:PORT][/?password_file=PATH&keepalive=S&...]
#     null://HUB_NAME            in process, for tests (DY9)
#     http://HOST:PORT           a server-role SegmentStoreForward Actor
# parameter: "link_id"           the link name in the topics (mqtt, null)
# parameter: "store_state"       "producer" (the default) or "both" (http)
# parameter: "ordered"           true (the default): with "producer", one
#                                segment in flight, in name order
# parameter: "grace_time"        seconds for an answer after "offered" (180)
# parameter: "outbox_period"     seconds between outbox scans (2.0)
# parameter: "sent_max_age"      seconds a segment stays in .sent/ (0: all)
# parameter: "retry_backoff_max" seconds, the upper back-off limit (3600)
# parameter: "queue_alert_s"     seconds before queue.alert (3600, 0: off)
# parameter: "max_payload"       bytes, the largest MQTT message (1900000)
# parameter: "inbox"             http only: the directory of the HTTP client
#
# Shared state: "outbox", "transport", "link_id", "store_state", "link",
#   "link_cause", "last_error", "queue.*", "sampled_utc",
#   "store_forwards.<id>", "metrics.*".  With no process MQTT connection
#   (a farm with no MQTT server), the share is in the log only.
#
# Threads: the transport calls back on its own threads.  Those callbacks
# only put an item on a bounded queue.  The element thread takes each item
# and runs the sender, so the sender has one thread.  Each share update
# goes to the event loop (aiko.event.queue_put()), so the event loop alone
# changes the share.
#
# To Do
# ~~~~~
# - "store_state" "consumer" (after the MVP)

import os
import queue
import threading
import time
from typing import Tuple

import aiko_services as aiko
from aiko_services.main.utilities import parse
from aiko_services.main.store_forward.store_forward_message import (
    LINK_EVENTS, LINK_ID, STORE_FORWARD_EVENTS, utc_now
)
from aiko_services.main.store_forward.store_forward_sender import (
    QUEUE_ALERT_S, RETRY_BACKOFF_MAX_S, SENT_MAX_AGE_S, STORE_STATES,
    StoreForwardSender, token
)

__all__ = ["SendStoreForward", "create_message"]

DEFAULT_GRACE_TIME = 180.0       # seconds (MVP plan 3.4)
DEFAULT_OUTBOX_PERIOD = 2.0      # seconds
EVENT_QUEUE_SIZE = 1024          # items: drop-newest, logged (P9)
_ERROR_PAUSE = 1.0               # seconds after an exception in the thread
_SUPERVISE_PERIOD = 2.0          # seconds between checks of the thread
TRANSPORTS = {"mqtt": "mqtt://", "null": "null://", "http": "http"}

def _boolean(value):
    return str(value).strip().lower() not in ("false", "0", "no", "off")

def create_message(transport, link_url, link_id, outbox, inbox=None,
                   max_payload=None, logger=None):
    """A StoreForwardMessage for the sending end.  Raises ValueError"""

    if transport not in TRANSPORTS:
        raise ValueError(f'transport "{transport}" must be one of '
                         f"{sorted(TRANSPORTS)}")
    if not str(link_url).startswith(TRANSPORTS[transport]):
        raise ValueError(f'link_url "{link_url}" does not agree with '
                         f'transport "{transport}"')
    if transport == "http":
        if not inbox:
            raise ValueError('transport "http" needs the parameter "inbox"')
        from aiko_services.main.store_forward.store_forward_http import (
            StoreForwardMessageHTTPClient
        )
        return StoreForwardMessageHTTPClient(link_url, inbox, outbox)
    from aiko_services.main.store_forward.store_forward_mqtt import (
        DEFAULT_MAX_PAYLOAD, StoreForwardMessageMQTTClient,
        StoreForwardMessageNull
    )
    if not link_id:
        raise ValueError(f'transport "{transport}" needs "link_id"')
    message_class = StoreForwardMessageMQTTClient  \
        if transport == "mqtt" else StoreForwardMessageNull
    return message_class(link_url, link_id, logger=logger,
        max_payload=int(max_payload or DEFAULT_MAX_PAYLOAD))

class _EventLoopSink:
    """Share updates from the element thread, applied on the event loop"""

    def __init__(self, element):
        self.element = element
        self.item_type = f"send_store_forward_{id(element)}"
        aiko.event.add_queue_handler(self._apply, [self.item_type])

    def update(self, key, value):
        aiko.event.queue_put(("update", key, value), self.item_type)

    def remove(self, key):
        aiko.event.queue_put(("remove", key, None), self.item_type)

    def close(self):
        aiko.event.remove_queue_handler(self._apply, [self.item_type])

    def _apply(self, item, item_type):
        operation, key, value = item
        try:
            if operation == "update":
                self.element.ec_producer.update(key, value)
            else:
                self.element.ec_producer.remove(key)
        except Exception as error:
            self.element.logger.warning(f"share {operation} {key}: {error}")

# --------------------------------------------------------------------------- #

class SendStoreForward(aiko.PipelineElement):
    def __init__(self, context: aiko.ContextPipelineElement):
        context.set_protocol("send_store_forward:0")
        context.call_init(self, "PipelineElement", context)
        # The share has no parameter names before start_stream():
        # get_parameter() reads the share before the PipelineDefinition
        self.share.update({"link": "unknown", "link_cause": "startup",
            "last_error": "-",
            "queue": {"depth": "0", "oldest_s": "0", "bytes": "0",
                      "alert": "false"},
            "sampled_utc": "-", "store_forwards": {}, "metrics": {}})
        self._thread = None
        self._supervising = False
        self._stop = threading.Event()
        self._events = queue.Queue(maxsize=EVENT_QUEUE_SIZE)
        self._dropped = 0
        self.message = None
        self.sender = None
        self._sink = None

    def _parameter(self, name, default):
        value, _ = self.get_parameter(name, default)
        return default if value is None else value

    # Stream lifecycle ------------------------------------------------------ #

    def start_stream(self, stream, stream_id):
        if self._thread and self._thread.is_alive():
            return aiko.StreamEvent.OKAY, {}       # one sender per element
        try:
            self._create()
        except (OSError, TypeError, ValueError) as error:
            diagnostic = f"SendStoreForward: {error}"
            self.logger.error(diagnostic)
            return aiko.StreamEvent.ERROR, {"diagnostic": diagnostic}
        self._stop.clear()
        self._start_thread()
        if not self._supervising:
            aiko.add_timer_handler(self._supervise, _SUPERVISE_PERIOD)
            self._supervising = True
        return aiko.StreamEvent.OKAY, {}

    def _start_thread(self):
        self._thread = threading.Thread(target=self._run, daemon=True,
            name=f"aiko_send_store_forward_{self.name}")
        self._thread.start()

    def _supervise(self):
        """Event loop timer: a sender thread that stopped starts again"""

        thread = self._thread
        if self._stop.is_set() or thread is None or thread.is_alive():
            return
        self.sender.add_metric("thread_restarts", 1)
        self.logger.error("SendStoreForward thread stopped: started again, "
            f"restarts {self.sender.metrics['thread_restarts']}")
        self._start_thread()

    def _create(self):
        outbox = str(self._parameter("outbox", ""))
        if not outbox:
            raise ValueError('parameter "outbox" is required')
        outbox = os.path.expanduser(outbox)
        transport = str(self._parameter("transport", "mqtt"))
        link_url = str(self._parameter("link_url", ""))
        link_id = str(self._parameter("link_id", ""))
        store_state = str(self._parameter("store_state",
            "both" if transport == "http" else "producer"))
        if store_state not in STORE_STATES:
            raise ValueError(f'store_state "{store_state}" must be one of '
                             f"{STORE_STATES}")
        if transport == "http" and store_state != "both":
            raise ValueError('transport "http" needs store_state "both"')
        if transport != "http" and store_state != "producer":
            raise ValueError(f'transport "{transport}" needs store_state '
                             '"producer"')
        self.outbox_period = float(self._parameter(
            "outbox_period", DEFAULT_OUTBOX_PERIOD))
        inbox = self._parameter("inbox", None)
        message = create_message(transport, link_url, link_id, outbox,
            inbox=os.path.expanduser(str(inbox)) if inbox else None,
            max_payload=self._parameter("max_payload", None),
            logger=self.logger)
        self._sink = _EventLoopSink(self)
        self.sender = StoreForwardSender(self._sink, self.logger, message,
            outbox,
            sent_max_age=float(self._parameter("sent_max_age",
                SENT_MAX_AGE_S)),
            queue_alert_s=float(self._parameter("queue_alert_s",
                QUEUE_ALERT_S)),
            retry_backoff_max=float(self._parameter("retry_backoff_max",
                RETRY_BACKOFF_MAX_S)),
            store_state=store_state,
            ordered=_boolean(self._parameter("ordered", True)),
            offer_timeout=float(self._parameter("grace_time",
                DEFAULT_GRACE_TIME)),
            offer_timeout_event="failed_timeout")
        self.message = message
        for key, value in (("outbox", self.sender.outbox),
                ("transport", transport), ("link_id", link_id or "-"),
                ("store_state", store_state)):
            self._sink.update(key, value)
        endpoint = message.start(self._on_command, self._on_event)
        self.logger.info(f"SendStoreForward: {endpoint}, outbox "
            f"{self.sender.outbox}, store_state {store_state}, ordered "
            f"{self.sender.ordered}, grace_time {self.sender.offer_timeout}")

    def process_frame(self, stream) -> Tuple[aiko.StreamEvent, dict]:
        return aiko.StreamEvent.OKAY, {}

    def stop_stream(self, stream, stream_id):
        self._stop.set()
        if self._supervising:
            aiko.remove_timer_handler(self._supervise)
            self._supervising = False
        thread = self._thread
        if thread and thread is not threading.current_thread():
            thread.join(5.0)
        self._thread = None
        if self.message:
            try:
                self.message.stop()
            except Exception as error:
                self.logger.warning(f"SendStoreForward stop: {error}")
            self.message = None
        if self._sink:
            self._sink.close()
            self._sink = None
        return aiko.StreamEvent.OKAY, {}

    # Transport callbacks: transport threads, queue only ------------------- #

    def _put(self, item):
        try:
            self._events.put_nowait(item)
        except queue.Full:
            self._dropped += 1
            self.logger.error(f"SendStoreForward: event queue full, "
                f"{self._dropped} dropped: {item[:3]}")

    def _on_command(self, payload) -> str:
        self._put(("command", payload))
        return "accepted"

    def _on_event(self, segment_id, event, detail):
        self._put(("event", str(segment_id), str(event), str(detail)))

    # Element thread -------------------------------------------------------- #

    def _run(self):
        try:
            self._loop()
        except BaseException as error:     # SystemExit: _supervise() restarts
            self.logger.exception(f"SendStoreForward thread stopped: {error!r}")
            raise

    def _loop(self):
        next_scan = 0.0
        while not self._stop.is_set():
            wait = max(0.0, min(0.5, next_scan - time.monotonic()))
            try:
                item = self._events.get(timeout=wait) if wait else  \
                    self._events.get_nowait()
            except queue.Empty:
                item = None
            try:
                if item and self._apply(item):
                    next_scan = 0.0          # an answer: the next file now
                if time.monotonic() >= next_scan:
                    next_scan = time.monotonic() + self.outbox_period
                    self.sender.scan()
            except Exception as error:     # never stop: log and go on
                self.logger.exception(f"SendStoreForward thread: {error}")
                self._stop.wait(_ERROR_PAUSE)

    def _apply(self, item):
        """Returns True for an answer, then the outbox is scanned at once"""

        if item[0] == "command":
            try:
                command, arguments = parse(item[1])
            except Exception:
                command, arguments = None, None
            if command == "acknowledge" and isinstance(arguments, list)  \
                    and len(arguments) == 3:
                self.sender.acknowledge(*arguments)
            else:
                self.sender.reject_command(
                    f"SendStoreForward: command refused: {item[1][:80]!r}")
            return True
        _, segment_id, event, detail = item
        if segment_id == LINK_ID:
            if event in LINK_EVENTS:
                self._link_event(event, detail)
        elif event in STORE_FORWARD_EVENTS:
            self.sender.store_forward_event(segment_id, event, detail)
            return event.startswith("failed_")
        return False

    def _link_event(self, event, detail):
        if event == "link_up":
            self._sink.update("link", f"up@{utc_now()}")
            self._sink.update("link_cause", token(detail))
            self.logger.info(f"SendStoreForward: link up: {detail}")
        elif event == "link_down":
            self._sink.update("link", f"down@{utc_now()}")
            self._sink.update("link_cause", token(detail))
            self.logger.warning(f"SendStoreForward: link down: {detail}")

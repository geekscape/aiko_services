#!/usr/bin/env python3
#
# Aiko Services: SegmentStoreForward Actor, one per host
# ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
# Bi-directional store / forward of segments (files: video segments, images,
# tensors) between two hosts across an unreliable link.  The Actor takes
# custody of a segment dropped in its outbox and delivers it to the peer's
# inbox, verified by sha256, resuming after any interruption.  The Actor
# owns all shared state and the one-way command surface; a
# StoreForwardMessage implementation (store_forward_http.py) moves the bytes
# and the "(command ...)" S-expressions between the hosts.
#
# Roles: the "server" host runs the HTTP routes; the "edge" host is always
# the client, polls the server and needs no inbound ports.  No Aiko Services
# (MQTT) traffic crosses the link: each host runs its own mosquitto and
# aiko_registrar, so its Actor appears on its own Dashboard.
#
# Sending is triggered by dropping a segment into the outbox (watched every
# --outbox_period seconds), or by publishing to the Actor's topic ...
#
#   mosquitto_pub -t $TOPIC_IN -m "(send_segment 0123abcd notes.txt)"
#
# Usage
# ~~~~~
#   Each host: mosquitto and aiko_registrar with AIKO_MQTT_HOST=localhost
#   Server host: pip install flask
#
#   aiko_store_forward server  \
#       --inbox ~/store_forward/in --outbox ~/store_forward/out  \
#       [--http_port_range 8080-8089] [--advertise_host HOST]  \
#       [--partial_directory DIR]     # parts, default <inbox>/.partial
#   aiko_store_forward edge  \
#       --inbox ~/store_forward/in --outbox ~/store_forward/out  \
#       --server_host HOST [--server_port 8080]   # IP address or host name
#       | --server_url http://HOST:8080  [--partial_directory DIR]
#
#   cp segment.mp4 ~/store_forward/out   # either host: to the peer's inbox
#
# Wire commands (one-way, no return values) ...
#   (send_segment SEGMENT_ID NAME)
#   (fetch_segment SEGMENT_ID NAME SIZE SHA256)     edge host only
#   (acknowledge SEGMENT_ID SHA256 STATUS)
#   (cancel SEGMENT_ID)
#   (forget SEGMENT_ID)
#
# Shared state (observe via aiko_dashboard) ...
#   role, inbox, outbox, partial_directory, http_endpoint | server_url
#   link            up@UTC | down@UTC | unknown  (ISO 8601 "Z" to the second)
#                   edge host: from the /out poll
#                   server host: from edge host activity, down after
#                   --link_timeout seconds without a poll
#   link_cause      one token: server_reachable, edge_polling, no_poll_<n>s,
#                   ConnectionError, ReadTimeout, http_<code>
#   link_changed_utc  when "link" last changed
#   last_error      <state>/<segment id or ->@UTC of the latest failure
#   queue.depth queue.oldest_s queue.bytes  segments in the outbox not yet
#                   delivered (waiting, queued and in flight)
#   queue.alert     true while queue.oldest_s exceeds --queue_alert_s
#                   (a warning is logged when it becomes true)
#   sampled_utc     when queue.* were last refreshed (every outbox scan)
#   peer.last_poll  server host: UTC of the last /out poll
#   store_forwards.<id>  queued|hashing|offered|connecting|sending|fetching|
#                   verifying|done|acked|cancelled|failed_*|rejected_*
#   received.<id>   receiving|verifying|ok|failed_sha256|failed_timeout|
#                   failed_store (the inbox refused the file)
#   progress.<id>   <bytes>/<size>
#                   (each table keeps the last STATE_LIMIT segments)
#   metrics.*       sent_bytes received_bytes resumes failures
#                   rejected_commands out_dropped link_downs retries
#   powered_up      held | released: whether this Actor is asking its host
#                   to stay powered up while segments wait (ADR-028)
#   powered_up_seconds  how long each claim asks for
#
# Connection ladder: the link sensor drives aiko.process.connection with a
# raise-only guard.  Link up sets ConnectionState.NETWORK only from NONE;
# link down lowers to NONE only from exactly NETWORK; the ladder is never
# touched at or above TRANSPORT (an MQTT connection to a local broker means
# the ladder mirrors the broker, not this link).
#
# Protocol: store_forward:0
#
# To Do
# ~~~~~
# - Actor discovery by name, protocol and tags replacing --server_url
# - Heart-beat with QoS statistics on the poll
# - MQTT push and store / forward StoreForwardMessage implementations
# - SQLite3 for the store / forward state-of-play

from abc import abstractmethod
import os
import sys
import threading
import time
from urllib.parse import urlsplit

import click

import aiko_services as aiko
from aiko_services.main.powered_up_client import PoweredUpClient
from aiko_services.main.utilities import get_hostname, parse

from aiko_services import __version__
from aiko_services.main.store_forward.store_forward_message import (
    CHUNK_SIZE, LINK_EVENTS, LINK_ID, MAX_SEGMENT_SIZE, NAME_EVENT,
    PROGRESS_EVENT, RECEIVED_EVENTS, RESUME_EVENT, STORE_FORWARD_EVENTS,
    FetchJob, partial_path, utc_now, valid_segment_name, valid_sha256,
    valid_segment_id
)
from aiko_services.main.store_forward.store_forward_sender import (  # noqa: F401
    BOOKKEEPING_LIMIT, QUEUE_ALERT_S, RETRY_AFTER_S, RETRY_BACKOFF_MAX_S,
    RETRY_BACKOFF_MIN_S, SENT_DIRECTORY, SENT_MAX_AGE_S, SENT_NAMES_LIMIT,
    STATE_LIMIT, SWEEP_PERIOD_S, StoreForwardSender,
    remember as _remember, token as _token
)

__all__ = [
    "ALLOWED_COMMANDS", "PROTOCOL", "PROTOCOL_TYPE",
    "SegmentStoreForward", "SegmentStoreForwardImpl"
]

_VERSION = 0

PROTOCOL_TYPE = "store_forward"
ACTOR_TYPE = "segment_store_forward"
PROTOCOL = f"{aiko.SERVICE_PROTOCOL_AIKO}/{PROTOCOL_TYPE}:{_VERSION}"

LINK_TIMEOUT = 10.0            # server: seconds without an Edge poll -> down
PARTIAL_MAX_AGE_S = 86400.0    # .part / .meta older than this are swept

# How long a claim on the host asks for, while the outbox has work.  It
# extends itself, so this is how long the host would stay up if this Actor
# stopped asking, and not how long the transfer may take.  Zero turns the
# claim off, which is what a host on mains supply wants
POWERED_UP_SECONDS = 300.0

_RECEIVED_STATES = {           # Message event -> received.<id>
    "receiving": "receiving",
    "received_verifying": "verifying",
    "received_ok": "ok",
    "received_failed_sha256": "failed_sha256",
    "received_failed_timeout": "failed_timeout",
    "received_failed_store": "failed_store"
}

# --------------------------------------------------------------------------- #

class SegmentStoreForward(aiko.Actor):
    """
    Takes custody of segments (files) for a peer host across an unreliable
    link and delivers them, verified by sha256, resuming after interruption
    (concepts/store_forward.md).  One Actor per host, role "server" or
    "edge".  Every method is one-way; outcomes are observed in share
    ("store_forwards.<id>", "received.<id>", "progress.<id>", "link",
    "metrics.*"), never returned.  Segment ids are hexadecimal, 8 to 32
    characters, chosen by the sender
    """
    aiko.Interface.default("SegmentStoreForward",
        "aiko_services.main.store_forward.store_forward."
        "SegmentStoreForwardImpl")

    @abstractmethod
    def send_segment(self, segment_id, name):
        """Get the outbox segment "name" to the peer.  Arguments: segment_id
        (hex token), name (file name inside the outbox, no path).
        Wire form: "(send_segment SEGMENT_ID NAME)" on topic_in.  Outcome:
        share "store_forwards.<id>" queued ... done, acked.
        Projection: command"""

    @abstractmethod
    def fetch_segment(self, segment_id, name, size, sha256):
        """Download a segment the peer offered (edge role only).  Arguments:
        segment_id, name, size (bytes), sha256 (hex).  Wire form:
        "(fetch_segment SEGMENT_ID NAME SIZE SHA256)", sent by the server
        role through its message layer.  Outcome: share "received.<id>" ok,
        then "(acknowledge ...)" back to the peer.  Projection: command"""

    @abstractmethod
    def acknowledge(self, segment_id, sha256, status):
        """Peer confirms a segment arrived intact.  Arguments: segment_id,
        sha256 (must match the segment sent), status ("okay").  Wire form:
        "(acknowledge SEGMENT_ID SHA256 STATUS)".  Outcome: share
        "store_forwards.<id>" acked and the outbox copy moves to .sent/.
        Idempotent.  Projection: command"""

    @abstractmethod
    def cancel(self, segment_id):
        """Stop a segment in progress.  Wire form: "(cancel SEGMENT_ID)".
        Outcome: share "store_forwards.<id>" cancelled when the worker
        notices.  Projection: command"""

    @abstractmethod
    def forget(self, segment_id):
        """Remove a segment from the shared state tables.  Wire form:
        "(forget SEGMENT_ID)".  Outcome: "store_forwards.<id>",
        "received.<id>" and "progress.<id>" are removed.
        Projection: command"""

# The HTTP "(command ...)" allow-list is seeded from the Interface (P12):
# only these public declarations may be dispatched from the peer.

ALLOWED_COMMANDS = frozenset(name
    for name, member in vars(SegmentStoreForward).items()
    if getattr(member, "__isabstractmethod__", False)
    and not name.startswith("_"))

# --------------------------------------------------------------------------- #

class SegmentStoreForwardImpl(SegmentStoreForward):
    def __init__(self, context):
        context.call_init(self, "Actor", context)
        parameters = context.get_parameters()
        self.message = parameters["message"]           # StoreForwardMessage
        self.inbox = os.path.realpath(parameters["inbox"])
        self.outbox = os.path.realpath(parameters["outbox"])
        self.partial_directory = partial_path(
            self.inbox, parameters.get("partial_directory"))
        self.outbox_period = float(parameters.get("outbox_period", 2.0))
        self.link_timeout = float(parameters.get("link_timeout", LINK_TIMEOUT))
        self.partial_max_age = float(
            parameters.get("partial_max_age", PARTIAL_MAX_AGE_S))
        sent_max_age = float(parameters.get("sent_max_age", SENT_MAX_AGE_S))
        queue_alert_s = float(parameters.get("queue_alert_s", QUEUE_ALERT_S))
        retry_backoff_max = float(
            parameters.get("retry_backoff_max", RETRY_BACKOFF_MAX_S))

        # A battery pack is a finite resource, so a host that must stay up
        # for this Actor asks for the time it needs and holds a Lease.  The
        # claim is taken while the outbox has work and released when it is
        # empty, so a power manager stops asking what work is left and
        # counts claims instead (ADR-028 decision 13).  Zero turns it off,
        # which is what a host on mains wants
        self.powered_up_seconds = float(
            parameters.get("powered_up_seconds", POWERED_UP_SECONDS))
        self._powered_up = PoweredUpClient(
            self, seconds=self.powered_up_seconds, reason="store_forward")  \
            if self.powered_up_seconds > 0 else None
        self.loop_thread = threading.get_ident()      # asserted by tests
        self.last_event_thread = None                  # asserted by tests

        self._jobs = {}            # segment_id -> SendJob | FetchJob
        self._names = {}           # segment_id -> segment name (bounded)
        self._sizes = {}           # segment_id -> size in bytes (bounded)
        self._last_sweep = 0.0     # monotonic time of the last partial sweep
        self._link = "unknown"
        self._last_poll = None     # monotonic time of the last Edge poll
        self._metrics = {
            "sent_bytes": 0, "received_bytes": 0, "resumes": 0,
            "failures": 0, "rejected_commands": 0, "out_dropped": 0,
            "link_downs": 0, "retries": 0, "sent_swept": 0
        }
        self.share.update({                            # initial snapshot
            "source_file": f"v{_VERSION}⇒ {__file__}",
            "role": self.message.role,
            "inbox": self.inbox,
            "outbox": self.outbox,
            "partial_directory": self.partial_directory,
            "link": "unknown",
            "link_cause": "startup",
            "link_changed_utc": utc_now(),
            "last_error": "-",
            "powered_up": "released",
            "powered_up_seconds": f"{self.powered_up_seconds:.0f}",
            "queue": {"depth": "0", "oldest_s": "0", "bytes": "0",
                      "alert": "false"},
            "sampled_utc": utc_now(),
            "store_forwards": {}, "received": {}, "progress": {},
            "metrics": dict(self._metrics)
        })

        # The send side (MVP plan Y3.2).  It shares the tables of the
        # receive side, and the older names stay for the existing tests
        self.sender = StoreForwardSender(self.ec_producer, self.logger,
            self.message, self.outbox, sent_max_age=sent_max_age,
            queue_alert_s=queue_alert_s,
            retry_backoff_max=retry_backoff_max,
            on_queue=self._claim_powered_up, metrics=self._metrics,
            names=self._names, sizes=self._sizes, jobs=self._jobs)
        self._sha256 = self.sender.sha256
        self._sent_names = self.sender.sent_names
        self._retry_after = self.sender.retry_after
        self._retry_backoff = self.sender.retry_backoff
        self._offered_at = self.sender.offered_at
        os.makedirs(self.partial_directory, exist_ok=True)
        endpoint = self.message.start(self._http_command, self._message_event)
        endpoint_key = "http_endpoint"  \
            if self.message.role == "server" else "server_url"
        self.ec_producer.update(endpoint_key, endpoint)

        if self._powered_up is not None:
            # Starts watching for a power manager.  It returns at once:
            # there may be none, and then a claim is simply never answered
            self._powered_up.open()
        if self.outbox_period > 0:
            aiko.event.add_timer_handler(self._outbox_scan, self.outbox_period)
        if self.message.role == "server":
            aiko.event.add_timer_handler(
                self._link_check, max(1.0, self.link_timeout / 2))

        self.logger.info(f"{self.message.role} {context.name}: {endpoint}")
        self.logger.info(f"inbox: {self.inbox}")
        self.logger.info(f"partial: {self.partial_directory}")
        self.logger.info(f"outbox: {self.outbox} (scan every "
            f"{self.outbox_period} s, sent segments move to "
            f"{SENT_DIRECTORY}/)")
        self.logger.info(f"{SENT_DIRECTORY}: "
            + (f"swept above {self.sent_max_age:.0f} s"
                if self.sent_max_age > 0 else "kept for ever"))
        print(f"MQTT topic: {self.topic_in}")

    # Send parameters: the sender holds them --------------------------------- #

    @property
    def sent_max_age(self):
        return self.sender.sent_max_age

    @sent_max_age.setter
    def sent_max_age(self, value):
        self.sender.sent_max_age = float(value)

    @property
    def queue_alert_s(self):
        return self.sender.queue_alert_s

    @queue_alert_s.setter
    def queue_alert_s(self, value):
        self.sender.queue_alert_s = float(value)

    # Wire commands (event-loop thread) ------------------------------------- #

    def send_segment(self, segment_id, name):
        self.sender.send_segment(segment_id, name)

    def fetch_segment(self, segment_id, name, size, sha256):
        if not valid_segment_id(segment_id):
            return self._reject_command(
                f"fetch_segment: bad id {segment_id!r} (hex, 8-32 chars)")
        if segment_id in self._jobs:
            return                                     # idempotent
        _remember(self._names, segment_id, str(name))
        if self.message.role != "edge":
            return self._reject_store_forward(segment_id, "rejected_role",
                "only the edge host fetches")
        try:
            size = int(size)
        except (TypeError, ValueError):
            size = -1
        if not valid_segment_name(name) or not valid_sha256(sha256)  \
            or size < 0 or size > MAX_SEGMENT_SIZE:
            return self._reject_store_forward(segment_id, "rejected_path",
                f"bad name, size or sha256: {name!r} {size} {sha256!r}")
        job = FetchJob(segment_id, name, size, sha256)
        if not self.message.fetch_segment(job):
            return self._reject_store_forward(segment_id, "rejected_busy",
                "fetch queue full")
        self._jobs[segment_id] = job
        _remember(self._sizes, segment_id, size)
        self._set_store_forward(segment_id, "fetching", f"{size} B")

    def acknowledge(self, segment_id, sha256, status):
        self.sender.acknowledge(segment_id, sha256, status)

    def cancel(self, segment_id):
        if not valid_segment_id(segment_id):
            return self._reject_command(f"cancel: bad id {segment_id!r}")
        self.sender.cancel(segment_id)

    def forget(self, segment_id):
        if not valid_segment_id(segment_id):
            return self._reject_command(f"forget: bad id {segment_id!r}")
        self.sender.forget(segment_id)
        for table in ("received", "progress"):
            if segment_id in self.share[table]:
                self.ec_producer.remove(f"{table}.{segment_id}")

    # Message layer hand-off (event-loop thread) ---------------------------- #

    def _store_forward_event(self, segment_id, event, detail):
        """Posted by _message_event() from message-layer threads.
        Reachable from the local bus too, so every argument is validated"""

        self.last_event_thread = threading.get_ident()
        if not isinstance(event, str) or not isinstance(detail, str):
            return self._reject_command("_store_forward_event: bad arguments")
        if segment_id == LINK_ID:
            if event in LINK_EVENTS:
                self._link_event(event, detail)
            return
        if not valid_segment_id(segment_id):
            return self._reject_command(
                f"_store_forward_event: bad id {segment_id!r}")
        name = self._names.get(segment_id, "?")

        if event in STORE_FORWARD_EVENTS:
            self.sender.store_forward_event(segment_id, event, detail)
        elif event in RECEIVED_EVENTS:
            state = _RECEIVED_STATES[event]
            self._set_state("received", segment_id, state)
            if event == "receiving" and "/" in detail:
                _remember(self._sizes, segment_id, int(detail.split("/")[1]))
            size = self._sizes.get(segment_id, 0)
            if event == "received_ok":
                self._add_metric("received_bytes", size)
                self.logger.info(
                    f"received {segment_id} {name}: ok, {size} B, "
                    f"sha256 {detail[:12]}, into {self.inbox}")
                if not self.message.send_command(
                    f"(acknowledge {segment_id} {detail} okay)"):
                    self.logger.warning(f"received {segment_id} {name}: "
                        "acknowledge not queued (command queue full)")
            elif event.startswith("received_failed"):
                self._add_metric("failures", 1)
                self._note_error(state, segment_id)
                self.logger.warning(
                    f"received {segment_id} {name}: {state} {detail}")
            elif event == "receiving" and detail.startswith("0/"):
                self.logger.info(f"receiving {segment_id}: {size} B")
        elif event == NAME_EVENT:
            if valid_segment_name(detail):
                _remember(self._names, segment_id, detail)
        elif event == PROGRESS_EVENT:
            self._set_state("progress", segment_id, detail)
        elif event == RESUME_EVENT:
            self._add_metric("resumes", 1)
            self.logger.info(f"store_forward {segment_id} {name}: "
                f"resumed at byte {detail}")
        else:
            self._reject_command(
                f"_store_forward_event {segment_id}: unknown event {event!r}")

    def _link_event(self, event, detail):
        cause, _, text = detail.partition(" ")    # "cause free text ..."
        if event == "link_up":
            self._set_link("up", cause or "server_reachable", text)
        elif event == "link_down":
            self._set_link("down", cause or "unreachable", text)
        elif event == "peer_poll":
            self._last_poll = time.monotonic()
            self.ec_producer.update("peer.last_poll", detail)
            if hasattr(self.message, "out_queue_depth"):
                self.ec_producer.update("out_queue_depth",
                    str(self.message.out_queue_depth()))
            if self._link != "up":
                self._set_link("up", "edge_polling", "edge host polling /out")
        elif event == "out_dropped":
            self._metrics["out_dropped"] = int(detail)
            self.ec_producer.update("metrics.out_dropped", detail)
            self.logger.warning(f"/out queue full: {detail} commands dropped")
        elif event == "rejected_command":
            self._add_metric("rejected_commands", 1)
            if not detail.startswith("local:"):  # local ones already logged
                self.logger.warning(
                    f"peer rejected or dropped a command: {detail}")

    def _link_check(self):
        """Server role timer: no edge poll for link_timeout -> link down"""

        if self._link != "up" or self._last_poll is None:
            return
        idle = time.monotonic() - self._last_poll
        if idle > self.link_timeout:
            self._set_link("down", f"no_poll_{int(idle)}s",
                f"no poll from the edge host for {int(idle)} s")

    def _set_link(self, state, cause, text=""):
        """Publish a link change with its cause and time, count link
        downs, then drive the Connection ladder (raise-only guard)"""

        if state == self._link:
            return
        self._link = state
        now = utc_now()
        cause = _token(cause)
        self.ec_producer.update("link", f"{state}@{now}")
        self.ec_producer.update("link_cause", cause)
        self.ec_producer.update("link_changed_utc", now)
        reason = f"{cause} {text}".strip()
        if state == "up":
            self.logger.info(f"link up: {reason}")
        else:
            self._add_metric("link_downs", 1)
            self.logger.warning(f"link down: {reason}")
        self._drive_network(state == "up")

    def _drive_network(self, up):
        """Raise-only guard on aiko.process.connection: NONE -> NETWORK when
        the link comes up, NETWORK -> NONE when it goes down, never any
        change at or above TRANSPORT (a broker connection outranks this
        sensor).  Runs on the event-loop thread under the Connection lock"""

        connection = aiko.process.connection
        try:
            connection.lock_acquire("SegmentStoreForwardImpl._set_link()")
            state = connection.get_state()
            if up and state == aiko.ConnectionState.NONE:
                connection.update_state(
                    aiko.ConnectionState.NETWORK, self.logger)
            elif not up and state == aiko.ConnectionState.NETWORK:
                connection.update_state(aiko.ConnectionState.NONE, self.logger)
        finally:
            connection.lock_release()

    # Callbacks invoked on Message threads: post, never touch state -------- #

    def _http_command(self, payload) -> str:
        result = "accepted"
        try:
            command, arguments = parse(payload)
        except Exception:                  # the parser raises on odd tokens
            result = "rejected_parse"
        else:
            if command not in ALLOWED_COMMANDS:
                result = "rejected_command"
            elif not isinstance(arguments, list) or not all(
                isinstance(argument, str) for argument in arguments):
                result = "rejected_parse"
        if result != "accepted":
            self.logger.warning(f"{result} from peer: {payload[:80]!r}")
            self._post_message(aiko.ActorTopic.IN, "_store_forward_event",
                [LINK_ID, "rejected_command", f"local:{result}"])
            return result
        self._post_message(aiko.ActorTopic.IN, command, arguments)
        return result

    def _message_event(self, segment_id, event, detail):
        self._post_message(aiko.ActorTopic.IN, "_store_forward_event",
            [str(segment_id), str(event), str(detail)])

    # Outbox watcher (event-loop timer): the sender lists, no hashing or IO

    def _outbox_scan(self):
        self.sender.scan()
        self._sweep_partial(time.monotonic())

    def _sweep_partial(self, now_monotonic, force=False):
        """Both roles: remove .part and .meta files older than
        partial_max_age from the partial directory, so a peer that never
        returns cannot fill the disk.  Other files there are left alone:
        the directory is configurable and may be shared"""

        if not force and now_monotonic - self._last_sweep < SWEEP_PERIOD_S:
            return
        self._last_sweep = now_monotonic
        try:
            entries = list(os.scandir(self.partial_directory))
        except OSError:
            return
        cutoff = time.time() - self.partial_max_age
        for entry in entries:
            if not entry.name.endswith((".part", ".meta")):
                continue
            try:
                if entry.is_file(follow_symlinks=False)  \
                    and entry.stat(follow_symlinks=False).st_mtime < cutoff:
                    os.remove(entry.path)
                    self.logger.info(f"swept stale partial {entry.name}")
            except OSError as os_error:
                self.logger.warning(f"sweep {entry.name}: {os_error}")

    def _sweep_sent(self, now_monotonic, force=False):
        self.sender.sweep_sent(now_monotonic, force)

    def _claim_powered_up(self, depth):
        """Hold a claim on the host while segments wait to go, and give it
        up when none do.

        The claim extends itself, so this only has to say whether there is
        still work.  A host with no power manager is unaffected: the claim
        is simply never answered"""

        if self._powered_up is None:
            return
        if depth > 0:
            if self._powered_up.claim():
                self.logger.info(
                    f"powered up claimed: {self.powered_up_seconds:.0f} s, "
                    f"{depth} segments wait")
            self.ec_producer.update("powered_up", "held")
        elif self._powered_up.release():
            self.logger.info("powered up released: the outbox is empty")
            self.ec_producer.update("powered_up", "released")

    # Shared state: bounded tables and counters ---------------------------- #

    def _set_store_forward(self, segment_id, state, detail=""):
        self.sender.set_store_forward(segment_id, state, detail)

    def _reject_store_forward(self, segment_id, state, diagnostic):
        self.sender.set_store_forward(segment_id, state, f"({diagnostic})")

    def _set_state(self, table, segment_id, state):
        """Keep each table to the last STATE_LIMIT segments: oldest first"""

        current = self.share.get(table, {})
        while segment_id not in current and len(current) >= STATE_LIMIT:
            self.ec_producer.remove(f"{table}.{next(iter(current))}")
        self.ec_producer.update(f"{table}.{segment_id}", state)

    def _add_metric(self, name, increment):
        self.sender.add_metric(name, increment)

    def _reject_command(self, diagnostic):
        self.sender.reject_command(diagnostic)

    def _note_error(self, state, segment_id="-"):
        self.sender.note_error(state, segment_id)

# --------------------------------------------------------------------------- #

DEFAULT_SERVER_PORT = 8080

def server_endpoint(server_url=None, server_host=None,
    server_port=DEFAULT_SERVER_PORT):
    """The edge host's server endpoint URL from --server_url or from
    --server_host [--server_port].  --server_url wins when both are given.
    A URL without a scheme is taken as HOST[:PORT]; a missing port is
    DEFAULT_SERVER_PORT.  A bare IPv6 host address gets its brackets"""

    if server_url and server_url.strip():
        url = server_url.strip()
        if "://" not in url:
            url = f"http://{url}"
        url = url.rstrip("/")
        parsed = urlsplit(url)
        if not parsed.hostname:
            raise click.BadParameter(
                f'"{server_url}" must be http://HOST[:PORT]',
                param_hint="--server_url")
        if parsed.port is None:
            host = parsed.hostname
            if ":" in host:
                host = f"[{host}]"
            url = f"{parsed.scheme}://{host}:{DEFAULT_SERVER_PORT}"
        return url
    if server_host and server_host.strip():
        host = server_host.strip()
        if ":" in host and not host.startswith("["):    # bare IPv6 address
            host = f"[{host}]"
        return f"http://{host}:{int(server_port)}"
    raise click.UsageError("edge: give --server_host HOST (IP address or "
        "host name) or --server_url http://HOST:PORT")

def _port_range(text):
    tokens = text.split("-")
    if len(tokens) == 1:
        tokens = [tokens[0], tokens[0]]
    try:
        first, last = int(tokens[0]), int(tokens[1])
    except ValueError:
        raise click.BadParameter(f'"{text}" must be PORT or FIRST-LAST')
    if first < 1 or last < first:
        raise click.BadParameter(f'"{text}" must be PORT or FIRST-LAST')
    return first, last

def _check_partial_directory(inbox, outbox, partial_directory):
    """The partial directory must not be the inbox or the outbox: parts
    there would be sent as segments, or be seen by the inbox's reader"""

    partial = partial_path(inbox, partial_directory)
    for option, directory in (("--inbox", inbox), ("--outbox", outbox)):
        if partial == os.path.realpath(directory):
            raise click.BadParameter(
                f"must not be the {option} directory {partial}",
                param_hint="--partial_directory")

def _run(name, role, message, inbox, outbox, outbox_period, link_timeout,
    partial_max_age, sent_max_age=SENT_MAX_AGE_S, partial_directory=None,
    powered_up_seconds=POWERED_UP_SECONDS, queue_alert_s=QUEUE_ALERT_S):

    parameters = {
        "message": message, "inbox": inbox, "outbox": outbox,
        "outbox_period": outbox_period, "link_timeout": link_timeout,
        "partial_max_age": partial_max_age,
        "sent_max_age": sent_max_age,
        "partial_directory": partial_directory,
        "powered_up_seconds": powered_up_seconds,
        "queue_alert_s": queue_alert_s
    }
    init_args = aiko.actor_args(name,
        parameters=parameters, protocol=PROTOCOL, tags=[f"role={role}"])
    try:
        aiko.compose_instance(SegmentStoreForwardImpl, init_args)
    except OSError as os_error:
        click.echo(f"store_forward {role}: cannot start: {os_error}", err=True)
        sys.exit(1)
    _process_run()

def _process_run():
    """Run the event loop.  No MQTT server is needed: segments move over the
    StoreForwardMessage layer, and a host with no broker (or a broker across
    the link that is down) must still store and forward.  MQTT is retried in
    the background.  A function of its own, so that a test can replace it
    without touching the process-global aiko.process"""

    aiko.process.run(mqtt_connection_required=False)

def _common_options(function):
    options = [
        click.option("--name", "-n", default=None,
            help="Actor name (default: store_forward_<hostname>_<role>)"),
        click.option("--inbox", "-i", required=True,
            type=click.Path(exists=True, file_okay=False),
            help="Directory that receives segments from the peer"),
        click.option("--outbox", "-o", required=True,
            type=click.Path(exists=True, file_okay=False),
            help="Directory watched for segments to send"),
        click.option("--partial_directory", "-pd", default=None,
            type=click.Path(file_okay=False),
            help="Directory for resumable parts and .meta sidecars "
                 "(default: <inbox>/.partial); set it when another "
                 "application reads the inbox"),
        click.option("--outbox_period", "-op", default=2.0, show_default=True,
            help="Seconds between outbox scans (0 disables)"),
        click.option("--chunk_size", "-cs", default=CHUNK_SIZE,
            show_default=True, help="Bytes per HTTP chunk"),
        click.option("--partial_max_age", "-pa", default=PARTIAL_MAX_AGE_S,
            show_default=True,
            help="Seconds before a stale part is swept from the partial "
                 "directory"),
        click.option("--sent_max_age", "-sa", default=SENT_MAX_AGE_S,
            show_default=True,
            help="Seconds a delivered segment is kept in .sent/ "
                 "(0 keeps every one, and a recording host fills its disk)"),
        click.option("--powered_up_seconds", "-pu", default=POWERED_UP_SECONDS,
            show_default=True,
            help="Seconds of host power to claim while segments wait "
                 "(0 does not claim, which suits a host on mains)"),
        click.option("--queue_alert_s", "-qa", default=QUEUE_ALERT_S,
            show_default=True,
            help="Seconds the oldest outbox segment may wait before "
                 "queue.alert is set and a warning logged (0 disables)")
    ]
    for option in reversed(options):
        function = option(function)
    return function

def _default_name(name, role):
    return name or f"store_forward_{get_hostname()}_{role}"

@click.group(help="Aiko Services: segment store / forward between two hosts")

def main():
    pass

@main.command(help="Run the server host Actor and its HTTP routes")
@_common_options
@click.option("--http_port_range", "-pr", default="8080-8089",
    show_default=True,
    help="TCP port or FIRST-LAST range to bind (Aiko Services ZMQ uses 6502)")
@click.option("--bind", "-b", default="0.0.0.0", show_default=True,
    help="Interface address to bind")
@click.option("--advertise_host", "-ah", default=None,
    help="Host name in the advertised endpoint (default: this host name)")
@click.option("--link_timeout", "-lt", default=LINK_TIMEOUT, show_default=True,
    help="Seconds without an edge host poll before link is down")

def server(name, inbox, outbox, partial_directory, outbox_period, chunk_size,
    partial_max_age, sent_max_age, powered_up_seconds, queue_alert_s,
    http_port_range, bind, advertise_host, link_timeout):

    _check_partial_directory(inbox, outbox, partial_directory)
    from aiko_services.main.store_forward.store_forward_http import (
        StoreForwardMessageHTTPServer
    )
    message = StoreForwardMessageHTTPServer(inbox, outbox, bind=bind,
        port_range=_port_range(http_port_range),
        advertise_host=advertise_host, chunk_size=chunk_size,
        partial_directory=partial_directory)
    _run(_default_name(name, "server"), "server", message,
        inbox, outbox, outbox_period, link_timeout, partial_max_age,
        sent_max_age,
        partial_directory, powered_up_seconds, queue_alert_s)

@main.command(help="Run the edge host Actor, polling the server host")
@_common_options
@click.option("--server_host", "-sh", default=None,
    help="server host IP address or host name (when .local names do not "
         "resolve, give the IP address)")
@click.option("--server_port", "-sp", default=DEFAULT_SERVER_PORT,
    show_default=True, help="server host HTTP port, with --server_host")
@click.option("--server_url", "-su", default=None,
    help="server host endpoint, e.g http://HOST:8080 (alternative to "
         "--server_host, wins when both are given)")
@click.option("--poll_period", "-pp", default=2.0, show_default=True,
    help="Seconds between /out polls")

def edge(name, inbox, outbox, partial_directory, outbox_period, chunk_size,
    partial_max_age, sent_max_age, powered_up_seconds, queue_alert_s,
    server_host, server_port, server_url, poll_period):

    _check_partial_directory(inbox, outbox, partial_directory)
    server_url = server_endpoint(server_url, server_host, server_port)
    from aiko_services.main.store_forward.store_forward_http import (
        StoreForwardMessageHTTPClient
    )
    message = StoreForwardMessageHTTPClient(server_url, inbox, outbox,
        poll_period=poll_period, chunk_size=chunk_size,
        partial_directory=partial_directory)
    _run(_default_name(name, "edge"), "edge", message,
        inbox, outbox, outbox_period, LINK_TIMEOUT, partial_max_age,
        sent_max_age,
        partial_directory, powered_up_seconds, queue_alert_s)

if __name__ == "__main__":
    main()

# --------------------------------------------------------------------------- #

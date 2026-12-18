# Aiko Services: StoreForward sender, the send logic of one outbox
# ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
# StoreForwardSender takes custody of the segments in an outbox and sends
# each one with a StoreForwardMessage implementation (HTTP, MQTT or null).
# The SegmentStoreForward Actor (store_forward.py) and the SendStoreForward
# PipelineElement both use it, so each sender has the same store layout,
# states, retry and back-off (MVP plan Y3.2, DC1) ...
#
#   outbox/          segments to send, sent in name order when "ordered"
#   outbox/.sent/    delivered segments, kept until "sent_max_age"
#
# The owner calls every method from one thread: the event loop of the
# Actor, or the thread of the PipelineElement.  The owner gives ...
#
#   sink     update(key, value) and remove(key) of the shared state:
#            the ECProducer, or an adapter that posts to the event loop
#   logger   a logging.Logger
#   message  a StoreForwardMessage, already started by the owner
#
# State option (DC3) and order (DC4), from MVP plan section 3.3 ...
#
#   store_state "both"      the receiver keeps the segment and the order.
#                           Several segments can be in flight.  "done"
#                           from the transport moves a segment to .sent/
#   store_state "producer"  the sender keeps the segment.  "acked" (an
#                           "okay" answer) moves a segment to .sent/.  With
#                           "ordered", one segment is in flight, in name
#                           order, and a failed segment blocks the next ones
#
# Shared state (the owner's share): store_forwards.<id>, last_error,
#   queue.depth, queue.oldest_s, queue.bytes, queue.alert, sampled_utc and
#   metrics.sent_bytes, failures, rejected_commands, retries, sent_swept
#
# To Do
# ~~~~~
# - SQLite3 for the state-of-play, so that a restart keeps the back-off

import os
import re
import time
import uuid

from aiko_services.main.store_forward.store_forward_message import (
    MAX_SEGMENT_SIZE, STORE_FORWARD_EVENTS, SendJob,
    resolve_within, utc_now, valid_segment_id, valid_segment_name,
    valid_sha256
)

__all__ = [
    "StoreForwardSender", "remember", "token",
    "BOOKKEEPING_LIMIT", "QUEUE_ALERT_S", "RETRY_AFTER_S",
    "REJECTED_DIRECTORY", "REJECTED_DETAILS", "RETRY_BACKOFF_MAX_S",
    "RETRY_BACKOFF_MIN_S", "SENT_DIRECTORY",
    "SENT_MAX_AGE_S", "SENT_NAMES_LIMIT", "STATE_LIMIT", "STORE_STATES",
    "SWEEP_PERIOD_S"
]

STATE_LIMIT = 3                # last segments kept per store_forwards /
                               # received / progress table: oldest evicted
BOOKKEEPING_LIMIT = 64         # ids remembered for sizes, names, sha256
SENT_NAMES_LIMIT = 1024        # outbox names already sent: drop oldest
SENT_DIRECTORY = ".sent"       # under the outbox: acknowledged segments
REJECTED_DIRECTORY = ".rejected"  # under the outbox: never sendable
# A failure with one of these details can never succeed: a retry would
# block the outbox for ever with "ordered".  The segment moves to
# .rejected/ (created when it is first needed), with an ERROR log
REJECTED_DETAILS = {("failed_size", "max_payload")}
RETRY_AFTER_S = 600.0          # server: re-offer a segment not acked by then
RETRY_BACKOFF_MIN_S = 60.0     # first re-send delay after a failure ...
RETRY_BACKOFF_MAX_S = 3600.0   # ... doubling up to this (P4: eventual)
# How long a delivered segment is kept in .sent/, as a receipt.  Zero keeps
# every one of them, which is what this did before the parameter existed,
# so an upgrade deletes nothing that nobody asked it to delete.  A host
# that records continuously wants this set: measured on one such host, the
# directory grew by 2,563 files and 479 MB in an hour, which fills 863 GB
# in about 75 days
SENT_MAX_AGE_S = 0.0
# A segment that waits in the outbox longer than this sets queue.alert and
# logs a warning: the link has been down, or too slow, for that long.  Zero
# turns the alert off
QUEUE_ALERT_S = 3600.0
SWEEP_PERIOD_S = 60.0          # how often a sweep runs
STORE_STATES = ("both", "producer")  # "consumer": after the MVP

_RETRY_STATES = ("failed_", "rejected_busy")  # send outcomes that retry
_FAILED_PREFIXES = ("failed_", "rejected_")
_LOG_INFO_STATES = {"queued", "offered", "done", "acked", "cancelled"}

def token(text, limit=32):
    """Reduce free text to one share-safe token, e.g "no poll for 4 s" ->
    "no_poll_for_4_s"; never starts with digits followed by a colon"""

    text = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(text)).strip("_")[:limit]
    return text or "-"

def remember(table, key, value, limit=BOOKKEEPING_LIMIT):
    table[key] = value
    while len(table) > limit:
        del table[next(iter(table))]

# --------------------------------------------------------------------------- #

class StoreForwardSender:
    def __init__(self, sink, logger, message, outbox,
        sent_max_age=SENT_MAX_AGE_S, queue_alert_s=QUEUE_ALERT_S,
        retry_backoff_max=RETRY_BACKOFF_MAX_S, store_state="both",
        ordered=True, offer_timeout=RETRY_AFTER_S, offer_timeout_event=None,
        on_queue=None, metrics=None, names=None, sizes=None, jobs=None):

        if store_state not in STORE_STATES:
            raise ValueError(f'store_state "{store_state}" must be one of '
                             f"{STORE_STATES}")
        self.sink = sink
        self.logger = logger
        self.message = message
        self.outbox = os.path.realpath(outbox)
        self.sent_max_age = float(sent_max_age)
        self.queue_alert_s = float(queue_alert_s)
        self.retry_backoff_max = max(float(retry_backoff_max),
                                     RETRY_BACKOFF_MIN_S)
        self.store_state = store_state
        self.ordered = bool(ordered)
        # One segment in flight, in name order (MVP plan section 3.3)
        self.one_in_flight = store_state == "producer" and self.ordered
        # Seconds after "offered" without an answer.  The Actor withdraws a
        # server offer then (offer_timeout_event None).  SendStoreForward
        # gives the segment "failed_timeout" ("grace_time")
        self.offer_timeout = float(offer_timeout)
        self.offer_timeout_event = offer_timeout_event
        self.on_queue = on_queue   # on_queue(depth): powered up claim

        # The owner can share these tables: the Actor's receive side uses
        # the names, sizes and jobs of the segments that it fetches
        self.jobs = jobs if jobs is not None else {}  # id -> SendJob ...
        self.names = names if names is not None else {}  # id -> name
        self.sizes = sizes if sizes is not None else {}  # id -> bytes
        self.sha256 = {}           # segment_id -> sha256 sent (bounded)
        self.sent_names = {}       # outbox name -> segment_id (bounded)
        self.pending_outbox = {}   # outbox name -> (size, mtime) seen once
        self.warned_names = set()  # outbox names already reported as bad
        self.retry_after = {}      # outbox name -> monotonic time to re-send
        self.retry_backoff = {}    # outbox name -> current back-off seconds
        self.offered_at = {}       # segment_id -> monotonic time offered
        self.store_forwards = {}   # segment_id -> state, the last STATE_LIMIT
        self.metrics = metrics if metrics is not None else {
            "sent_bytes": 0, "failures": 0, "rejected_commands": 0,
            "retries": 0, "sent_swept": 0}
        self._last_sent_sweep = 0.0
        self._queue_state = None   # last published (depth, oldest_s, bytes)
        self._queue_alert = False

        os.makedirs(os.path.join(self.outbox, SENT_DIRECTORY), exist_ok=True)

    # Commands -------------------------------------------------------------- #

    def send_segment(self, segment_id, name):
        if not valid_segment_id(segment_id):
            return self.reject_command(
                f"send_segment: bad id {segment_id!r} (hex, 8-32 chars)")
        if segment_id in self.jobs or segment_id in self.store_forwards:
            return                                     # idempotent
        remember(self.names, segment_id, str(name))
        path = resolve_within(self.outbox, name)
        if not path:
            return self._reject_store_forward(segment_id, "rejected_path",
                "name must be [A-Za-z0-9_-][A-Za-z0-9._-]* and inside outbox")
        if not os.path.isfile(path):
            return self._reject_store_forward(segment_id, "rejected_missing",
                f"{path} is not a regular file")
        size = os.path.getsize(path)
        if size > MAX_SEGMENT_SIZE:
            return self._reject_store_forward(segment_id, "rejected_size",
                f"{size} B exceeds {MAX_SEGMENT_SIZE} B")
        job = SendJob(segment_id, name, path, size)
        if not self.message.send_segment(job):
            self.schedule_retry(segment_id, "rejected_busy")
            return self._reject_store_forward(segment_id, "rejected_busy",
                "send queue full")
        self.jobs[segment_id] = job
        remember(self.sizes, segment_id, size)
        self.set_store_forward(segment_id, "queued", f"{size} B")

    def acknowledge(self, segment_id, sha256, status):
        """"okay" from the receiver.  A late "okay" for an earlier send of
        the same segment is true too: the receiver has it"""

        if not valid_segment_id(segment_id):
            return self.reject_command(f"acknowledge: bad id {segment_id!r}")
        expected = self.sha256.get(segment_id)
        if expected and expected == sha256 and status == "okay":
            name = self._name_of(segment_id)
            self.set_store_forward(segment_id, "acked")
            self.message.cancel(segment_id)           # release any offer
            self.move_to_sent(segment_id)
            self.jobs.pop(segment_id, None)   # delivered: not in flight
            self.offered_at.pop(segment_id, None)
            if self.store_state == "producer" and name:
                self._forget_sends_of(name, except_id=segment_id)
        else:
            self.logger.warning(f"acknowledge {segment_id} "
                f"{self.names.get(segment_id, '?')}: ignored, status "
                f"{status!r}, sha256 {str(sha256)[:12]!r} expected "
                f"{(expected or '?')[:12]!r}")

    def cancel(self, segment_id):
        job = self.jobs.get(segment_id)
        if job:
            job.cancel.set()
            self.logger.info(f"cancel {segment_id} {job.name}: requested")
        self.message.cancel(segment_id)

    def forget(self, segment_id):
        if segment_id in self.store_forwards:
            del self.store_forwards[segment_id]
            self.sink.remove(f"store_forwards.{segment_id}")
        for table in (self.jobs, self.names, self.sizes, self.sha256):
            table.pop(segment_id, None)

    # Events from the StoreForwardMessage implementation ------------------- #

    def store_forward_event(self, segment_id, event, detail):
        """One of STORE_FORWARD_EVENTS for a segment that this sender sent"""

        if event not in STORE_FORWARD_EVENTS:
            return False
        state = event
        if event == "failed_http":
            state = f"failed_http_{detail}"
        self.set_store_forward(segment_id, state, detail)
        if event in ("offered", "done", "sending") and valid_sha256(detail):
            remember(self.sha256, segment_id, detail)
        if event == "offered":
            self.offered_at[segment_id] = time.monotonic()
        if event == "done":
            self.add_metric("sent_bytes", self.sizes.get(segment_id, 0))
            if isinstance(self.jobs.get(segment_id), SendJob):
                self.move_to_sent(segment_id)
        if state.startswith(_FAILED_PREFIXES):
            self.add_metric("failures", 1)
        if (event, detail) in REJECTED_DETAILS:
            self.move_to_rejected(segment_id, state, detail)
        elif state.startswith(_RETRY_STATES):
            self.schedule_retry(segment_id, state)
        if state.startswith(_FAILED_PREFIXES)  \
            or state in ("done", "acked", "cancelled"):
            self.jobs.pop(segment_id, None)
            self.offered_at.pop(segment_id, None)
        return True

    # Outbox scan: list only, no hashing or IO ------------------------------ #

    def scan(self):
        """List the outbox, send each stable segment, publish queue.*,
        withdraw stale offers and sweep .sent/"""

        try:
            entries = list(os.scandir(self.outbox))
        except OSError as os_error:
            self.logger.warning(f"outbox scan failed: {os_error}")
            return
        if self.one_in_flight:
            entries.sort(key=lambda entry: entry.name)
        blocked = self.one_in_flight and self._in_flight()
        seen = set()
        now = time.time()
        now_monotonic = time.monotonic()
        depth, oldest, size_total = 0, None, 0
        for entry in entries:
            name = entry.name
            if name.startswith(".")  \
                or not entry.is_file(follow_symlinks=False):
                continue
            stat = entry.stat(follow_symlinks=False)
            depth += 1                       # in the outbox: not delivered yet
            size_total += stat.st_size
            oldest = stat.st_mtime if oldest is None  \
                else min(oldest, stat.st_mtime)
            if blocked:                      # an earlier segment goes first
                if self.one_in_flight and name not in self.sent_names  \
                        and name not in self.retry_after  \
                        and valid_segment_name(name):
                    # Check the size now, so that this segment can go at the
                    # first scan after the earlier one is acknowledged
                    signature = (stat.st_size, stat.st_mtime_ns)
                    seen.add(name)
                    if self.pending_outbox.get(name) != signature:
                        self.pending_outbox[name] = signature
                continue
            if name in self.sent_names:
                blocked = self.one_in_flight
                continue
            if name in self.retry_after:
                if now_monotonic < self.retry_after[name]:
                    blocked = self.one_in_flight
                    continue                 # still backing off
                del self.retry_after[name]
            if not valid_segment_name(name):
                if name not in self.warned_names:
                    self.warned_names.add(name)
                    self.logger.warning(f"outbox: ignoring {name!r}, names "
                        "must match [A-Za-z0-9_-][A-Za-z0-9._-]{0,127}")
                continue
            signature = (stat.st_size, stat.st_mtime_ns)
            seen.add(name)
            blocked = self.one_in_flight
            if self.pending_outbox.get(name) == signature:  # stable: send
                del self.pending_outbox[name]
                segment_id = uuid.uuid4().hex[:12]
                if name in self.retry_backoff:
                    self.add_metric("retries", 1)
                    self.logger.info(
                        f"retry {name}: re-sending as {segment_id}")
                remember(self.sent_names, name, segment_id, SENT_NAMES_LIMIT)
                self.send_segment(segment_id, name)
            else:
                self.pending_outbox[name] = signature   # still being written
        for name in list(self.pending_outbox):
            if name not in seen:
                del self.pending_outbox[name]
        self.publish_queue(depth, 0 if oldest is None else int(now - oldest),
            size_total)
        self.retry_stale_offers(now_monotonic)
        self.sweep_sent(now_monotonic)

    def _in_flight(self):
        return any(isinstance(job, SendJob) for job in self.jobs.values())

    # Retry and sweep: nothing stays stuck, nothing grows without bound --- #

    def schedule_retry(self, segment_id, state):
        """A send that failed, or an offer never acknowledged, returns to
        the outbox scan after a doubling back-off with a fresh id"""

        name = self._name_of(segment_id)
        if not name or not os.path.isfile(os.path.join(self.outbox, name)):
            return                           # nothing left to re-send
        backoff = self.retry_backoff.get(name, RETRY_BACKOFF_MIN_S / 2)
        backoff = min(backoff * 2, self.retry_backoff_max)
        self.retry_backoff[name] = backoff
        self.retry_after[name] = time.monotonic() + backoff
        self.sent_names.pop(name, None)
        self.logger.warning(f"store_forward {segment_id} {name}: {state}, "
            f"re-send in {int(backoff)} s")

    def retry_stale_offers(self, now_monotonic):
        """An offer that is not acknowledged within offer_timeout.  The
        Actor (server role) withdraws it and offers it again.  With an
        offer_timeout_event, the segment gets that event, for example
        "failed_timeout", unless it was delivered in the meantime"""

        for segment_id, offered_at in list(self.offered_at.items()):
            if now_monotonic - offered_at < self.offer_timeout:
                continue
            del self.offered_at[segment_id]
            self.message.cancel(segment_id)              # withdraw the offer
            if self.offer_timeout_event is None:
                self.schedule_retry(segment_id, "offer_not_acked")
                self.jobs.pop(segment_id, None)
                continue
            name = self._name_of(segment_id)
            if name and os.path.isfile(os.path.join(self.outbox, name)):
                self.store_forward_event(segment_id,
                    self.offer_timeout_event,
                    f"no_answer_{int(self.offer_timeout)}s")
            else:                                # a late answer delivered it
                self.jobs.pop(segment_id, None)

    def sweep_sent(self, now_monotonic, force=False):
        """Remove delivered segments from .sent/ once they are older than
        sent_max_age, so that a host which records continuously cannot fill
        its own disk.

        A segment is here because the far end acknowledged it, so the copy
        is a receipt and not the data.  Zero keeps every one, which is what
        this did before the parameter existed.

        Only this directory, and only files: it is under the outbox, which
        the sender made itself, but a sweep that deletes is worth the two
        checks.

        One log line for each sweep, and not for each file.  A normal sweep
        removes thousands, and a line for each would bury everything else in
        the journal"""

        if self.sent_max_age <= 0:
            return
        if not force  \
            and now_monotonic - self._last_sent_sweep < SWEEP_PERIOD_S:
            return
        self._last_sent_sweep = now_monotonic
        directory = os.path.join(self.outbox, SENT_DIRECTORY)
        try:
            entries = list(os.scandir(directory))
        except OSError:
            return
        cutoff = time.time() - self.sent_max_age
        removed, freed, failed = 0, 0, 0
        for entry in entries:
            try:
                if not entry.is_file(follow_symlinks=False):
                    continue
                stat = entry.stat(follow_symlinks=False)
                if stat.st_mtime >= cutoff:
                    continue
                size = stat.st_size
                os.remove(entry.path)
                removed += 1
                freed += size
            except OSError:
                failed += 1
        if removed:
            self.add_metric("sent_swept", removed)
            self.logger.info(
                f"swept {removed} delivered segments from "
                f"{SENT_DIRECTORY}/, {freed / 1e6:.1f} MB, older than "
                f"{self.sent_max_age:.0f} s")
        if failed:
            self.logger.warning(
                f"{SENT_DIRECTORY}/ sweep: {failed} could not be removed")

    def publish_queue(self, depth, oldest_s, size_total):
        """queue.* only when changed; sampled_utc on every scan"""

        state = (depth, oldest_s, size_total)
        if state != self._queue_state:
            self._queue_state = state
            self.sink.update("queue.depth", str(depth))
            self.sink.update("queue.oldest_s", str(oldest_s))
            self.sink.update("queue.bytes", str(size_total))
        self._check_queue_alert(depth, oldest_s)
        self.sink.update("sampled_utc", utc_now())
        if self.on_queue:
            self.on_queue(depth)

    def _check_queue_alert(self, depth, oldest_s):
        """queue.alert true while the oldest waiting segment is older than
        queue_alert_s; a warning when it rises, information when it clears"""

        alert = self.queue_alert_s > 0 and depth > 0  \
            and oldest_s > self.queue_alert_s
        if alert == self._queue_alert:
            return
        self._queue_alert = alert
        self.sink.update("queue.alert", "true" if alert else "false")
        if alert:
            self.logger.warning(f"outbox: {depth} segments waiting, oldest "
                f"{oldest_s} s, above queue_alert_s {self.queue_alert_s:.0f}")
        else:
            self.logger.info("outbox: queue alert cleared")

    def _name_of(self, segment_id):
        job = self.jobs.get(segment_id)
        if isinstance(job, SendJob):
            return job.name
        for sent_name, sent_id in self.sent_names.items():
            if sent_id == segment_id:
                return sent_name
        if self.store_state == "producer":   # a late answer: MVP plan 3.4
            return self.names.get(segment_id)
        return None

    def _forget_sends_of(self, name, except_id):
        """A late "okay" delivered "name": stop the other sends of it"""

        for segment_id, job in list(self.jobs.items()):
            if segment_id != except_id  \
                and isinstance(job, SendJob) and job.name == name:
                job.cancel.set()
                self.message.cancel(segment_id)
                self.jobs.pop(segment_id, None)
                self.offered_at.pop(segment_id, None)

    def move_to_sent(self, segment_id):
        name = self._name_of(segment_id)
        if not name:
            return
        source = os.path.join(self.outbox, name)
        target = os.path.join(self.outbox, SENT_DIRECTORY, name)
        try:
            if os.path.isfile(source):
                os.replace(source, target)
        except OSError as os_error:
            self.logger.warning(
                f"store_forward {segment_id} {name}: move to "
                f"{SENT_DIRECTORY}/ failed: {os_error}")
        self.sent_names.pop(name, None)
        self.retry_backoff.pop(name, None)             # delivered: reset
        self.retry_after.pop(name, None)

    def move_to_rejected(self, segment_id, state, detail):
        name = self._name_of(segment_id)
        if not name:
            return
        source = os.path.join(self.outbox, name)
        directory = os.path.join(self.outbox, REJECTED_DIRECTORY)
        try:
            os.makedirs(directory, exist_ok=True)
            if os.path.isfile(source):
                os.replace(source, os.path.join(directory, name))
        except OSError as os_error:
            self.logger.error(f"store_forward {segment_id} {name}: move to "
                f"{REJECTED_DIRECTORY}/ failed: {os_error}")
            return self.schedule_retry(segment_id, state)
        self.add_metric("rejected_segments", 1)
        self.sent_names.pop(name, None)
        self.retry_backoff.pop(name, None)
        self.retry_after.pop(name, None)
        self.logger.error(f"store_forward {segment_id} {name}: {state} "
            f"{detail}: moved to {REJECTED_DIRECTORY}/, not sent again")

    # Shared state: bounded tables and counters ---------------------------- #

    def set_store_forward(self, segment_id, state, detail=""):
        while segment_id not in self.store_forwards  \
            and len(self.store_forwards) >= STATE_LIMIT:
            oldest = next(iter(self.store_forwards))
            del self.store_forwards[oldest]
            self.sink.remove(f"store_forwards.{oldest}")
        self.store_forwards[segment_id] = state
        self.sink.update(f"store_forwards.{segment_id}", state)
        name = self.names.get(segment_id, "?")
        if valid_sha256(detail):
            detail = f"sha256 {detail[:12]}"
        if state.startswith(_FAILED_PREFIXES):
            self.note_error(state, segment_id)
            self.logger.warning(
                f"store_forward {segment_id} {name}: {state} {detail}"
                .rstrip())
        elif state in _LOG_INFO_STATES:
            self.logger.info(
                f"store_forward {segment_id} {name}: {state} {detail}"
                .rstrip())
        else:
            self.logger.debug(f"store_forward {segment_id} {name}: {state}")

    def _reject_store_forward(self, segment_id, state, diagnostic):
        self.set_store_forward(segment_id, state, f"({diagnostic})")

    def add_metric(self, name, increment):
        self.metrics[name] = self.metrics.get(name, 0) + int(increment)
        self.sink.update(f"metrics.{name}", str(self.metrics[name]))

    def reject_command(self, diagnostic):
        self.logger.warning(diagnostic)
        self.add_metric("rejected_commands", 1)
        self.note_error("rejected_command")

    def note_error(self, state, segment_id="-"):
        """last_error: one token "<state>/<segment id or ->@<utc>"; the
        diagnosable free text goes to the WARNING log"""

        self.sink.update("last_error",
            f"{token(state)}/{segment_id}@{utc_now()}")

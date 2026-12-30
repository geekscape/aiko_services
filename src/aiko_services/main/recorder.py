#!/usr/bin/env python3
#
# Aiko Services: Recorder
# ~~~~~~~~~~~~~~~~~~~~~~~
# Records the log records of other Services on disk, and republishes the
# newest ones as shared state, so that the Dashboard and any other client
# reads the log of a Service it did not watch at the time.
#
# One ring buffer for each topic, held in an LRU cache of topics.  A busy
# system has more log topics than a Recorder should hold, so the least
# recently used topic is evicted, and its shared state goes with it.  Its
# stored records stay.
#
# The disk is record_store.py.  A disk fault, or a disk with little free
# space, does not stop the Recorder: it continues in memory, and reports
# "storage.state" and "metrics.not_stored".
#
# Usage
# ~~~~~
# aiko_recorder [--lru_cache_size N] [--ring_buffer_size N]
#               [--store STORAGE_URL | --no_store]
#               [--reply_limit N] [--write_period SECONDS]
#               [--storage_free PERCENT] [TOPIC_FILTER]
#
# Where TOPIC_FILTER defaults to "<namespace>/+/+/+/log"
# and   STORAGE_URL  defaults to "file:~/.aiko_services/recorder/<namespace>/"
#
#   mosquitto_sub -t '#' -v        # watch everything, in another terminal
#   aiko_registrar &
#   aiko_recorder &
#   aiko_dashboard                 # select the Recorder, then press S
#
# Both sizes are shared variables as well as options, so a Dashboard
# changes them while the Recorder runs.  A smaller LRU cache evicts at
# once, and a smaller ring buffer keeps the newest records.  Small sizes
# are how a person sees the edge cases sooner ...
#
#   aiko_recorder -l 2 -r 2        # two topics, two records each
#
# An Actor, so a client adds a filter while it runs ...
#
#   mosquitto_pub -t <topic_path>/in -m "(record_start aiko/+/+/+/out)"
#   mosquitto_pub -t <topic_path>/in -m "(record_stop aiko/+/+/+/out)"
#
# Deny by default (P12, ADR-023): the functions of the Interface, and
# "set_log_level".  "stop" is refused: "exit" ends the process.
#
# To Do
# ~~~~~
# - Replay, which s_02_InterfaceComposition says lands here
# - A recording identity of its own, instead of the filter
# - Publish the whole ring buffer, not only the newest record.  Measured:
#   a depth of 128 is about 8 KB for each record published, for each
#   attached consumer, so this waits on a decision about coalescing
# - Why doesn't the Python MQTT client subscribe("+/+/+/+/log") work ?

import click
from abc import abstractmethod
import base64
from collections import deque
from datetime import datetime, timedelta, timezone
import functools
import math
import os
import shutil
import signal
import time
import unicodedata

from aiko_services.main import *
from aiko_services.main.record_store import (
    FLAG_ABRUPT, FLAG_ABSENT, FLAG_BINARY, FLAG_ENDED, FLAG_REDACTED, KINDS,
    NAME_SIZE, RecordStoreFileImpl, lock_store, record_store_args
)
from aiko_services.main.response import check_topic_response, send_response
from aiko_services.main.storage import StorageFileImpl
from aiko_services.main.utilities import *

__all__ = [
    "LRU_CACHE_SIZE", "PROTOCOL", "RING_BUFFER_SIZE", "Recorder",
    "RecorderImpl", "SERVICE_TYPE", "open_store", "run_recorder"
]

_VERSION = 1

SERVICE_TYPE = "recorder"
PROTOCOL = f"{SERVICE_PROTOCOL_AIKO}/{SERVICE_TYPE}:{_VERSION}"

LRU_CACHE_SIZE = 128     # topics held at once
REPLY_LIMIT = 4096       # records in one reply
RING_BUFFER_SIZE = 128   # log records held for each topic
STORAGE_FREE = 10        # percent: storage stops when less space is free
WRITE_PERIOD = 1.0       # seconds between writes to the disk

RESTORE_FILES = 8        # read by a start, to fill the ring buffers
PUBLISH_PERIOD = 1.0     # seconds, at least, between values of a counter
REPORT_PERIOD = 60.0     # seconds, at least, between equal storage reports

# Shared variables that only the Recorder changes: record_form.md, section 6.1.
# Each topic has "lru_cache.TOPIC" too
CONTAINERS = ("lru_cache", "metrics", "storage")
STATES = frozenset((
    "filters", "metrics.evicted", "metrics.not_stored", "metrics.pending",
    "metrics.records", "metrics.topics", "registrar", "storage.damaged",
    "storage.lost", "storage.state", "storage.url"))

COUNT_MAXIMUM = 65_536   # records that a request can ask for
SOURCES_MAXIMUM = 64     # in one request

# The text of a reply for a record that has no text of its own
FLAG_TEXTS = {
    FLAG_ABRUPT: "abrupt stop", FLAG_ENDED: "process ended",
    FLAG_REDACTED: "[redacted]"
}

STORE_URL = f"file:~/.aiko_services/recorder/{get_namespace()}/"

# The functions a client may call (P12, ADR-023).  "recorder_handler" is
# the subscription callback: it takes the transport's (aiko, topic,
# payload) and a subscription delivers it, so no client calls it and it is
# taken off the allow list
FUNCTIONS = None    # composed below, once Recorder is declared

# The shared variables a client may change, and the bounds on each
PARAMETERS = {           # type, minimum, maximum
    "lru_cache_size": (int, 1, 4096),
    "ring_buffer_size": (int, 1, 4096),
    "reply_limit": (int, 1, 65_536),
    "storage_free": (int, 0, 99),
    "write_period": (float, 0.1, 60.0),
}

# --------------------------------------------------------------------------- #

class Recorder(Actor):
    """
    Ring-buffers the log topics that match each filter, and republishes
    them as shared state for the Dashboard (concepts/recorder.md).

    A client adds a filter while it runs, with record_start()
    """
    Interface.default("Recorder", "aiko_services.main.recorder.RecorderImpl")

    @abstractmethod
    def exit(self):
        """End the process, after a normal stop.  Projection: command"""

    @abstractmethod
    def list(self, topic_response, kind, sources):
        """The stored sources of this kind, "log" or "history".  "sources"
        has 1 to 64 names, or "*" for all.  For "log", a name can be an MQTT
        topic filter.  Reply: "(item_count N)", then N messages
        "(response (SOURCE COUNT FIRST_TIME LAST_TIME) ...)".  Projection:
        request/response"""

    @abstractmethod
    def read(self, topic_response, kind, sources, count, duration):
        """The newest stored records, oldest first.  "count" is a number of
        records and "duration" is in seconds, or "*".  "reply_limit" applies
        too.  Reply: "(item_count N)", then N messages, for "log"
        "(response (SOURCE NUMBER TIME TEXT [FLAG]) ...)".  For "history",
        KEY is before the text.  Projection: request/response"""

    @abstractmethod
    def record_start(self, topic_path_filter):
        """Record the log topics that match this filter as well.  The
        filter is the identity of a recording, so recording one twice
        changes nothing.  Projection: command"""

    @abstractmethod
    def record_stop(self, topic_path_filter):
        """Stop recording this filter.  Its records stay.  Projection:
        command"""

    @abstractmethod
    def recorder_handler(self, aiko, topic, payload_in):
        """Record one message into the topic's ring buffer and publish it
        via the ECProducer ("lru_cache.<topic>" share key).  Invoked by
        subscription to a filter, never by a client.  Projection:
        command"""

# "exit" has the one name for the end of the process, so "stop" is not here
FUNCTIONS = interface_functions(
    Recorder, extra=("set_log_level", )) - {"recorder_handler"}

class RecorderImpl(Recorder):
    """"record_store" is None for a Recorder with no store.  "store_lock" is
    the file descriptor of its lock.  "store_error" is the reason that the
    disk gave no store: the Recorder then operates in memory only"""

    def __init__(self, context, topic_path_filter,
        lru_cache_size=LRU_CACHE_SIZE, ring_buffer_size=RING_BUFFER_SIZE,
        record_store=None, store_lock=None, store_url=None, store_error=None,
        reply_limit=REPLY_LIMIT, storage_free=STORAGE_FREE,
        write_period=WRITE_PERIOD):

        context.call_init(
            self, "FunctionGate", context, functions=FUNCTIONS)
        context.call_init(self, "Actor", context)

        self.ring_buffer_size = int(ring_buffer_size)
        self.lru_cache = LRUCache(int(lru_cache_size))
    # The counters are held here and published from here, never read back
    # from the share: a share item is writable from the "control" topic,
    # so a count taken from the share is a count a client can set, and it
    # is a string once they have
        self._records = 0
        self._evicted = 0
        self._not_stored = 0

        self._store = record_store
        self._store_lock = store_lock
        self._store_error = store_error
        self._reports = {}          # state: time of its last report
        self._restored = record_store is None
        self.reply_limit = int(reply_limit)
        self.storage_free = int(storage_free)
        self.write_period = float(write_period)
        self._storage_state = "restoring" if record_store  \
            else "fault" if store_error else "none"
        self._store_url = store_url
        self._damaged = self._lost = None      # None: not available
        self._registrar = None                 # topic path of the primary
        self._corrections = set()              # names that a client changed

        self._filters = []
        self._subscriptions = []    # they have each filter, with no overlap
        self.share.update({
            "source_file": f"v{_VERSION}⇒ {__file__}",
        # One item for each recorded topic, holding its newest log record
            "lru_cache": {},
            "lru_cache_size": self.lru_cache.size,
            "ring_buffer_size": self.ring_buffer_size,
            "reply_limit": self.reply_limit,
            "storage_free": self.storage_free,
            "write_period": self.write_period,
            "filters": [],
            "metrics": {
                "records": 0,     # log records recorded
                "topics": 0,      # topics held, which is the LRU cache length
                "evicted": 0,     # topics evicted, each one losing its records
            },
            "storage": {"state": self._storage_state},
        })
        if self._storage_state != "none":
            self.share["metrics"].update({
                "pending": 0,     # records that wait to go to the disk
                "not_stored": 0,  # records that did not go to the disk
            })
        if store_url:
            self.share["storage"]["url"] = store_url
        self.ec_producer.add_handler(self._ec_producer_change_handler)
        self.set_registrar_handler(self._registrar_handler)

        self.record_start(topic_path_filter)
        if store_error:
            self.logger.error(f"No store, records are in memory only: "
                              f"{store_error}")
        if self._store:                        # one function for each timer
            event.add_timer_handler(self._restore_timer, 0.0)
            event.add_timer_handler(self._write_timer, self.write_period)
        event.add_timer_handler(self._publish_timer, PUBLISH_PERIOD)

    def _ec_producer_change_handler(self, command, item_name, item_value):
    # "log_level" is the Actor's, which handles it through self.logger.
    # The Recorder had its own handler for it, and its own module logger,
    # when it refined Service
    # Each publication of the Recorder arrives here too, with the value in
    # force, and thus changes nothing
        if item_name in PARAMETERS:
            self._set_parameter(item_name, item_value)
        elif item_name in CONTAINERS or  \
            (item_name in STATES or item_name.startswith("lru_cache.")) and  \
            item_value != self._state_of(item_name):
            self._correct(item_name)

    def _correct(self, item_name):
        """Publish the value in force, after the ECProducer published the
        value of the client.  If it is before, a consumer keeps the value of
        the client"""

        if not self._corrections:
            event.add_timer_handler(self._correct_timer, 0.0)
        self._corrections.add(item_name)

    def _correct_timer(self):
        event.remove_timer_handler(self._correct_timer)
        names, self._corrections = self._corrections, set()
        states = [*STATES, *(f"lru_cache.{topic}" for topic in self.lru_cache)]
        for container in names.intersection(CONTAINERS):
            self.ec_producer.remove(container)     # it can be one value
            names.update(name for name in states
                         if name.startswith(f"{container}."))
        for name in sorted(names.difference(CONTAINERS)):
            value = self._parameter(name) if name in PARAMETERS  \
                else self._state_of(name)
            self._publish(name, value)
        self._corrections.clear()                  # from remove(), above

    def _publish(self, name, value):
        """A value that is not available is absent"""

        if value is None:
            self.ec_producer.remove(name)
        else:
            self.ec_producer.update(name, value)

    def _state_of(self, name):
        """The value in force of a shared variable that only the Recorder
        changes, or None.  It is called for each record"""

        container, _, topic = name.partition(".")
        if container == "lru_cache":           # get() makes a topic newer
            records = self.lru_cache.lru_cache.get(topic)
            return self._record_text(records[-1])  \
                if records and "." not in topic else None
        if name == "metrics.pending":
            if self._storage_state == "none":
                return None
            return self._store.waiting() if self._store else 0
        if name == "metrics.not_stored" and self._storage_state == "none":
            return None
        return {
            "filters": list(self._filters),
            "metrics.evicted": self._evicted,
            "metrics.not_stored": self._not_stored,
            "metrics.records": self._records,
            "metrics.topics": len(self.lru_cache),
            "registrar": self._registrar,
            "storage.damaged": self._damaged,
            "storage.lost": self._lost,
            "storage.state": self._storage_state,
            "storage.url": self._store_url}.get(name)

    def _registrar_handler(self, action, registrar):
        self._registrar = registrar.get("topic_path")  \
            if action == "found" and registrar else None

    def _parameter(self, item_name):
        return self.lru_cache.size if item_name == "lru_cache_size"  \
            else getattr(self, item_name)

    def _set_parameter(self, item_name, item_value):
        """Apply a value a client changed, and publish the one in force, so
        that a bad Dashboard edit converges back"""

        value_type, minimum, maximum = PARAMETERS[item_name]
        in_force = self._parameter(item_name)
        try:
            value = value_type(item_value)
        except (OverflowError, TypeError, ValueError):
            value = None
        if value == in_force:
            return                              # our own publication
        self._correct(item_name)
        if value is None or not minimum <= value <= maximum:
            self.logger.warning(f"{item_name} must be {minimum} to {maximum}, "
                            f"not {item_value!r:.80}: unchanged")
            return
        if item_name == "lru_cache_size":
            for topic, _ in self.lru_cache.resize(value):
                self._forget(topic)
        else:
            setattr(self, item_name, value)
        if item_name == "ring_buffer_size":
            for topic in list(self.lru_cache):
                records = self.lru_cache.get(topic)
                self.lru_cache.put(topic, deque(records, maxlen=value))
        if item_name == "write_period" and self._store:
            event.remove_timer_handler(self._write_timer)
            event.add_timer_handler(self._write_timer, value)
        self.ec_producer.update(item_name, value)
        self._publish_metrics()
        self.logger.info(f"{item_name}: {value}")
        if item_name == "storage_free":
            self._write_timer()                 # it can change the state

    def exit(self):
        aiko.process.terminate()

    def record_start(self, topic_path_filter):
        """Record the topics that match this filter as well"""

        if not topic_filter_is_valid(topic_path_filter):
            self.logger.warning(
                f"Not a topic filter: {topic_path_filter!r:.300}")
            return
        if topic_path_filter in self._filters:
            return                              # already recording it
        self._filters.append(topic_path_filter)
        self._subscribe()
        self.ec_producer.update("filters", list(self._filters))
        self.logger.info(f"Record: {topic_path_filter}")

    def record_stop(self, topic_path_filter):
        """Stop recording this filter.  Its records stay"""

        if topic_path_filter not in self._filters:
            self.logger.warning(f"Not recording: {topic_path_filter}")
            return
        self._filters.remove(topic_path_filter)
        self._subscribe()
        self.ec_producer.update("filters", list(self._filters))
        self.logger.info(f"Record stop: {topic_path_filter}")

    def _forget(self, topic):
        """Remove an evicted topic's shared state, or a consumer keeps its
        last log record for ever"""

        if "." not in topic:
            self.ec_producer.remove(f"lru_cache.{topic}")
        self._evicted += 1
        self.ec_producer.update("metrics.evicted", self._evicted)

    def _publish_metrics(self):
        self.ec_producer.update("metrics.topics", len(self.lru_cache))

    def _subscribe(self):
        """Filters that overlap get one subscription, because an MQTT server
        can send one copy of a message for each subscription.  The new ones
        are first: a message at that moment can arrive two times, but it is
        not lost"""

        states = [_state_filter(name) for name in self._filters]  \
            if self._store else []             # they are for the end marks
        subscriptions = topic_filter_cover(
            [*self._filters, *(name for name in states if name)])
        for topic_filter in subscriptions:
            if topic_filter not in self._subscriptions:
                self.add_message_handler(
                    self._message_handler, topic_filter, binary=True)
        for topic_filter in self._subscriptions:
            if topic_filter not in subscriptions:
                self.remove_message_handler(
                    self._message_handler, topic_filter)
        self._subscriptions = subscriptions

    def _message_handler(self, aiko, topic, payload_in):
        """A subscription can have more topics than the filters.  Each
        payload arrives as bytes, and most of them are text"""

        if topic.endswith("/0/state") and payload_in == b"(absent)":
            self._process_ended(topic.removesuffix("0/state"))
        if not any(topic_filter_match(topic_filter, topic)
                   for topic_filter in self._filters):
            return
        try:
            payload_in = payload_in.decode("utf-8")
        except UnicodeDecodeError:
            pass
        self.recorder_handler(aiko, topic, payload_in)

    def recorder_handler(self, aiko, topic, payload_in):
        self._restore_timer()                  # earlier records are first
        self._store_record(topic, payload_in)

        ring_buffer = self.lru_cache.get(topic)
        if ring_buffer is None:
            ring_buffer = deque(maxlen=self.ring_buffer_size)
            evicted = self.lru_cache.put(topic, ring_buffer)
            if evicted:
                self._forget(evicted[0])
            self._publish_metrics()

    # The record is stored and published as it arrived.  It used to have
    # its parentheses turned into braces, and a replace() that was meant
    # to remove a non-breaking space but had an ordinary space on both
    # sides, so it did nothing at all.  Neither is necessary: generate()
    # gives a value with a space, a parenthesis, a quote, a newline or a
    # non-breaking space a length prefix, and parse() returns it exactly.
    # Measured over ten awkward records, and the tests hold that
        ring_buffer.append(payload_in)
        self._publish_newest(topic, payload_in)
        self._records += 1
        self.ec_producer.update("metrics.records", self._records)

    def _publish_newest(self, topic, payload):
        """The name of a shared variable has two parts at most, and a dot is
        between them.  A host name can have dots, and an error here is a new
        log record of this Recorder: it would record that one, and so on.
        The records of such a topic are in the store and in memory"""

        if "." not in topic:
            self.ec_producer.update(
                f"lru_cache.{topic}", self._record_text(payload))

# Store: Recorder plan, sections 4.2, "Store", and 4.15, "Damage and abrupt
# stops"

    def _restore_timer(self):
        """Fill the ring buffers, before the first message is recorded.  The
        time that it takes has a bound: the number of files"""

        if self._restored:
            return
        self._restored = True
        event.remove_timer_handler(self._restore_timer)

        def is_recorded(topic):
            return any(topic_filter_match(topic_filter, topic)
                       for topic_filter in self._filters)

        for topic, records in self._store.newest("log", is_recorded,
            self.lru_cache.size, self.ring_buffer_size, RESTORE_FILES):
            payloads = [
                "[redacted]" if record.flag == FLAG_REDACTED
                else record.payload for record in records]
            self.lru_cache.put(
                topic, deque(payloads, maxlen=self.ring_buffer_size))
            self._publish_newest(topic, payloads[-1])
        self._publish_metrics()
        self._find_damage()
        self._write_timer()

    def _store_record(self, topic, payload):
        """Only the records of log topics go to the store.  Each other topic
        is in memory only (Recorder plan, section 4.1)"""

        if not topic.endswith("/log") or self._storage_state == "none":
            return
        number = None
        if self._store and self._storage_state != "stopped":
            try:
                number = self._store.add("log", topic, payload)
            except ValueError as error:        # not a correct source
                self._report("source", str(error))
        if number is None:
            self._not_stored += 1

    def _process_ended(self, topic_path_process):
        """Mark the end in each source of this process, because a host uses a
        process id again.  A source whose newest line is this mark gets no
        second one"""

        self._restore_timer()
        if self._storage_state not in ("storing", "fault") or not self._store:
            return
        for source in self._store.list("log"):
            if source.startswith(topic_path_process) and  \
                any(topic_filter_match(topic_filter, source)
                    for topic_filter in self._filters) and  \
                self._store.read("log", [source], 1)[-1].flag != FLAG_ENDED:
                self._store.add("log", source, None)

    def _write_timer(self):
        if not self._store or not self._restored:
            return
        if self._store.flush():
            free = self._space_free()
            state = "storing"
            if free is not None and free < self.storage_free:
                state = "stopped"
        else:
            state = "fault"
        if state != self._storage_state:
            self._storage_state = state
            self.ec_producer.update("storage.state", state)
            if state == "fault":
                self._find_damage()
            self._report(state, {
                "storing": "Records go to the store",
                "stopped": "Records do not go to the store: less than "
                          f"{self.storage_free}% of the disk is free",
                "fault": f"The disk has an error: {self._error()}"
            }[state])

    def _find_damage(self):
        """What the store found so far.  Its cost increases with the number
        of files, so it is not done each second"""

        report = self._store.check(quick=True).values()
        self._damaged = sum(kind["damaged"] for kind in report)
        self._lost = sum(kind["absent"] for kind in report)

    def _error(self):
        for report in self._store.check(quick=True).values():
            if report["error"]:
                return report["error"]
        return "unknown"

# Requests: concepts/recorder.md, "Requests" and "Replies"

    def list(self, topic_response, kind, sources):
        def items():
            found = self._store.list(kind)
            names = self._names(kind, sources, found)
            newest = sorted(((source, *found[source]) for source in found
                if names is None or source in names),
                key=lambda item: item[3])[-self.reply_limit:]
            return sorted(newest)
        self._reply("list", topic_response, kind, items)

    def read(self, topic_response, kind, sources, count, duration):
        def items():
            limit = _limit("count", count, int, COUNT_MAXIMUM)
            seconds = _limit("duration", duration, float, math.inf)
            names = self._names(kind, sources)
            if names is not None and not names:
                return []
            records = self._store.read(
                kind, names, min(limit or COUNT_MAXIMUM, self.reply_limit))
            if any(record.flag == FLAG_ABSENT for record in records):
                self._find_damage()
            if seconds:
                start = _time_before(seconds)
                records = [record for record in records
                           if record.at is None or record.at >= start]
            return [_item_of(kind, record) for record in records]
        self._reply("read", topic_response, kind, items)

    def _reply(self, function, topic_response, kind, items):
        """Send the items.  A request that is refused gets "(item_count 0)",
        and its reason goes to the log"""

        try:
            check_topic_response(topic_response)
        except ValueError as error:
            self._report(f"{function} topic", f"{function} refused: {error}")
            return
        self._restore_timer()
        try:
            if self._storage_state in ("none", "stopped", "fault"):
                raise ValueError(f"The storage state is {self._storage_state}")
            if kind not in KINDS:
                raise ValueError(f"Incorrect kind: {kind!r:.80}")
            response = items()
        except ValueError as error:
            self._report(function, f"{function} refused: {error}")
            response = []
        send_response(topic_response, response)

    def _names(self, kind, sources, found=None):
        """The exact names of the sources that a request asks for, or None
        for all of them"""

        if not isinstance(sources, list) or  \
            not 1 <= len(sources) <= SOURCES_MAXIMUM:
            raise ValueError(f"Incorrect sources: {sources!r:.300}")
        if sources == ["*"]:
            return None
        names, filters = set(), []
        for source in sources:
            correct = isinstance(source, str) and  \
                1 <= len(source) <= NAME_SIZE and  \
                not any(unicodedata.category(character) == "Cc"
                        for character in source)
            if correct and kind == "log":
                correct = topic_filter_is_valid(source)
            if not correct:
                raise ValueError(f"Incorrect source: {source!r:.300}")
            if kind == "log" and ("+" in source or "#" in source):
                filters.append(source)
            else:
                names.add(source)
        if filters:
            names.update(source for source in found or self._store.list(kind)
                if any(topic_filter_match(topic_filter, source)
                       for topic_filter in filters))
        return names

    def _report(self, name, text):
        """A state can change often, and this Recorder records its own log"""

        time_now = time.monotonic()
        if time_now >= self._reports.get(name, time_now):
            self._reports[name] = time_now + REPORT_PERIOD
            log = self.logger.info if name == "storing"  \
                else self.logger.warning
            log(text)

    @staticmethod
    def _space_free():
        """Percent of the file system, or None if it is not known"""

        try:
            usage = shutil.disk_usage(".")
            return 100 * usage.free / usage.total
        except (OSError, ZeroDivisionError):
            return None

    def _publish_timer(self):
        """Publish each state that changed, at most one time each second"""

        for name in ("registrar", "metrics.pending", "metrics.not_stored",
                     "storage.damaged", "storage.lost"):
            value = self._state_of(name)
            if self.ec_producer.get(name) != value:
                self._publish(name, value)

    def close_store(self):
        """A normal stop: each record is on the disk, then the stop mark.  A
        local function"""

        for timer in (
            self._restore_timer, self._write_timer, self._publish_timer,
            self._correct_timer):
            event.remove_timer_handler(timer)
        if not self._store:
            return
        store, self._store = self._store, None
        if not store.close():
            self.logger.error("The last records did not go to the store")
        if self._store_lock is not None:
            os.close(self._store_lock)
        self._storage_state = "none"

    def _record_text(self, payload):
        """The shared state has text only, and bytes can be large"""

        return payload if isinstance(payload, str)  \
            else f"binary: {len(payload)} bytes"

    def get_records(self, topic):
        """The ring buffer of one topic, oldest first.  A record that is not
        text is bytes, as it arrived.  A local read: the
        shared state carries only the newest record of each topic, until
        the To Do above is settled"""

        ring_buffer = self.lru_cache.get(topic)
        return list(ring_buffer) if ring_buffer else []

# --------------------------------------------------------------------------- #

def _state_filter(topic_filter):
    """The topics that show the end of each process whose log topics agree
    with this filter, or None if it has no log topics"""

    levels = topic_filter.split("/")
    if levels[-1] == "#":
        levels.pop()
        levels += ["+"] * (5 - len(levels))
    if len(levels) != 5 or levels[4] not in ("log", "+"):
        return None
    return "/".join([*levels[:3], "0/state"])

def _limit(name, value, value_type, maximum):
    """A limit of a request, or None for "*" """

    if value == "*":
        return None
    try:
        limit = value_type(value)
    except (OverflowError, TypeError, ValueError):
        limit = 0
    if not 1 <= limit <= maximum or limit == math.inf:
        raise ValueError(f"Incorrect {name}: {value!r:.80}")
    return limit

def _time_before(seconds):
    """The time that many seconds before now, in the form of an arrival
    time.  The two can thus be compared as text"""

    try:
        at = _time_now() - timedelta(seconds=seconds)
    except OverflowError:
        return ""
    return at.isoformat(timespec="microseconds")

def _time_now():
    return datetime.now(tz=timezone.utc)

def _item_of(kind, record):
    """The values of a record in a reply"""

    text = FLAG_TEXTS.get(record.flag, record.payload)
    if record.flag == FLAG_BINARY:
        text = base64.b64encode(text).decode()
    item = [record.source, record.number, record.at or "*"]
    if kind == "history":
        item.append(record.key or "*")
    item.append(str(text))
    return [*item, record.flag] if record.flag else item

@functools.cache
def _create_storage():
    """One for the process, because two Actors that are not registered cannot
    have one name.  An Actor that is not registered has no topic path, and
    subscribes to "None/in".  Any client can publish there, for example a
    function that removes the log, so the subscriptions are removed"""

    storage = StorageFileImpl.create_storage(
        "recorder_storage", register_service=False)
    for topic in (storage.topic_in, storage.topic_control):
        for handler in list(aiko.process._message_handlers.get(topic, [])):
            aiko.process.remove_message_handler(handler, topic)
    return storage

def store_directory(store_url):
    """The directory of a STORAGE_URL.  A ValueError if it is not "file:" """

    scheme, _, pathname = store_url.partition(":")
    if scheme != "file" or not pathname:
        raise ValueError(f'The store must be "file:DIRECTORY": {store_url}')
    return os.path.abspath(os.path.expanduser(pathname))

def open_store(store_url):
    """Make or open a store, and give the init_args of a RecorderImpl.  The
    current directory becomes the directory of the store.

    A ValueError if this process must not use the store: another one has it,
    it is a copy, or it has a later version.  After a disk error, the
    Recorder operates in memory, and the arguments have the reason"""

    directory = store_directory(store_url)
    init_args = {"store_url": f"file:{directory}/"}
    lock = None
    try:
        if not os.path.isdir(directory):
            os.makedirs(directory, mode=0o700)
        os.chdir(directory)
        lock = lock_store()
        StorageFileImpl.initialize()
        record_store = compose_instance(
            RecordStoreFileImpl, record_store_args(_create_storage()))
        return {**init_args, "record_store": record_store, "store_lock": lock}
    except OSError as error:
        if lock is not None:
            os.close(lock)
        return {**init_args, "store_error": str(error)}
    except ValueError:
        if lock is not None:
            os.close(lock)
        raise

def run_recorder(init_args):
    """Run until "exit", Ctrl-C or SIGTERM.  Each one is a normal stop.

    A signal can arrive while a record is written, so its handler raises no
    exception, but for a second Ctrl-C.  A signal before the event loop
    starts needs the timer"""

    recorder = compose_instance(RecorderImpl, init_args)
    stop = False

    def signal_handler(signal_number, _):
        nonlocal stop
        if stop and signal_number == signal.SIGINT:
            raise KeyboardInterrupt
        stop = True
        aiko.process.terminate()

    def stop_timer():
        if stop:
            aiko.process.terminate()

    for signal_number in (signal.SIGINT, signal.SIGTERM):
        signal.signal(signal_number, signal_handler)
    event.add_timer_handler(stop_timer, 0.25)
    try:
        aiko.process.run()
    finally:
        recorder.close_store()

@click.command("main", help="Recorder Service")
@click.option("--lru_cache_size", "-l", type=click.INT,
    default=LRU_CACHE_SIZE, help="Topics held at once")
@click.option("--ring_buffer_size", "-r", type=click.INT,
    default=RING_BUFFER_SIZE, help="Log records held for each topic")
@click.option("--store", "store_url", default=STORE_URL, show_default=True,
    metavar="STORAGE_URL", help="Store of the records")
@click.option("--no_store", is_flag=True, help="Keep records in memory only")
@click.option("--reply_limit", type=click.IntRange(1, 65_536),
    default=REPLY_LIMIT, show_default=True, help="Records in one reply")
@click.option("--write_period", type=click.FloatRange(0.1, 60.0),
    default=WRITE_PERIOD, show_default=True,
    help="Seconds between writes to the store")
@click.option("--storage_free", type=click.IntRange(0, 99),
    default=STORAGE_FREE, show_default=True,
    help="Percent of the disk that stays free")
@click.argument("topic_path_filter", nargs=1, required=False,
    default=f"{get_namespace()}/+/+/+/log")

def main(lru_cache_size, ring_buffer_size, store_url, no_store,
    reply_limit, write_period, storage_free, topic_path_filter):

    tags = ["ec=true"]  # TODO: Add ECProducer tag before add to Registrar
    init_args = actor_args(SERVICE_TYPE, None, None, PROTOCOL, tags)
    init_args["topic_path_filter"] = topic_path_filter
    init_args["lru_cache_size"] = lru_cache_size
    init_args["ring_buffer_size"] = ring_buffer_size
    init_args["reply_limit"] = reply_limit
    init_args["write_period"] = write_period
    init_args["storage_free"] = storage_free
    if not no_store:
        try:
            init_args.update(open_store(store_url))
        except ValueError as error:
            raise SystemExit(f"Error: {error}")
    run_recorder(init_args)

if __name__ == "__main__":
    main()

# --------------------------------------------------------------------------- #

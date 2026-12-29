#!/usr/bin/env python3
#
# Aiko Services tests: the time of a log record
# ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
# A log record on the bus starts with the UTC time of its event.  The
# console shows the same record in local time.  Every test pins the zone
# with TZ.  No MQTT server: the handler gets a stand-in for "aiko".

import itertools
import logging
import os
import time
from types import SimpleNamespace

import pytest

from aiko_services.main.utilities import (
    display_log_record, get_logger, LoggingHandlerMQTT, utc_iso_to_datetime
)

MELBOURNE = "Australia/Melbourne"
LONDON = "Europe/London"
EVENT = 1_798_479_322.897123           # 2026-12-28T17:35:22.897123 UTC
BUS = "2026-12-28T17:35:22.897123+00:00     INFO           RECORDER text"
TOPIC = "aikotest/host/1/1/log"

_NAMES = itertools.count()             # get_logger() adds to a named logger

@pytest.fixture
def zone(monkeypatch):
    """Pin the zone for one test, and put the old one back"""

    if not hasattr(time, "tzset"):
        pytest.skip("TZ only takes effect where time.tzset() exists")

    def _zone(name):
        monkeypatch.setitem(os.environ, "TZ", name)
        time.tzset()
    yield _zone
    monkeypatch.undo()
    time.tzset()

class Bus:
    """The parts of "aiko" that LoggingHandlerMQTT uses"""

    def __init__(self, connected=True):
        self.published = []
        self.connected = connected
        self.handlers = []
        self.connection = SimpleNamespace(add_handler=self._add_handler)
        self.message = SimpleNamespace(
            publish=lambda topic, payload: self.published.append(payload))

    def _add_handler(self, handler):
        self.handlers.append(handler)
        self._notify(handler)

    def _notify(self, handler):
        connection = SimpleNamespace(is_connected=lambda _: self.connected)
        handler(connection, None)

    def connect(self):
        self.connected = True
        for handler in self.handlers:
            self._notify(handler)

@pytest.fixture
def make_logger():
    made = []

    def _make_logger(handler):
        name = f"test_logger_{next(_NAMES)}.recorder"
        logger = get_logger(name, "INFO", handler)
        made.append((logger, handler))
        return logger
    yield _make_logger
    for logger, handler in made:
        logger.removeHandler(handler)

def event(created=EVENT, message="text"):
    record = logging.LogRecord(
        "RECORDER", logging.INFO, __file__, 1, message, (), None)
    record.created = created
    record.msecs = (created - int(created)) * 1000
    return record

def test_the_bus_gets_utc(zone, make_logger):
    zone(MELBOURNE)
    bus = Bus()
    handler = LoggingHandlerMQTT(bus, TOPIC, "true")
    make_logger(handler)

    handler.handle(event())

    assert bus.published == [BUS]
    stamp = bus.published[0].split()[0]
    assert utc_iso_to_datetime(stamp).timestamp() == pytest.approx(EVENT)

def test_the_console_gets_local_time(zone, make_logger, capsys):
    zone(MELBOURNE)
    bus = Bus()
    handler = LoggingHandlerMQTT(bus, TOPIC, "all")
    make_logger(handler)

    handler.handle(event())

    assert capsys.readouterr().out ==  \
        "2026-12-29 04:35:22.897 AEDT     INFO           RECORDER text\n"
    assert bus.published == [BUS]

def test_no_console_output_unless_asked(make_logger, capsys):
    handler = LoggingHandlerMQTT(Bus(), TOPIC, "true")
    make_logger(handler)

    handler.handle(event())

    assert capsys.readouterr().out == ""

def test_a_stream_handler_gets_local_time(zone, make_logger, capsys):
    zone(MELBOURNE)
    handler = logging.StreamHandler()
    make_logger(handler)

    assert handler.format(event()).startswith(
        "2026-12-29 04:35:22.897 AEDT ")

def test_a_record_that_waited_keeps_its_time(make_logger):
    bus = Bus(connected=False)
    handler = LoggingHandlerMQTT(bus, TOPIC, "true")
    make_logger(handler)

    handler.handle(event())            # the event is long before "now"
    assert bus.published == []
    bus.connect()

    assert bus.published == [BUS]

def test_the_fraction_is_always_there(make_logger):
    bus = Bus()
    handler = LoggingHandlerMQTT(bus, TOPIC, "true")
    make_logger(handler)

    handler.handle(event(created=1_798_479_322.0))

    stamp = bus.published[0].split()[0]
    assert stamp == "2026-12-28T17:35:22.000000+00:00"
    assert len(stamp) == 32

def test_a_repeated_record_is_counted_once(make_logger, capsys):
    """Two formats of one record must not count it two times"""

    bus = Bus()
    handler = LoggingHandlerMQTT(bus, TOPIC, "all")
    handler.repeated_period = 60
    make_logger(handler)

    for _ in range(3):
        handler.handle(event())

    assert handler.record_repeat_count == 2
    assert len(bus.published) == 1

def test_a_repeated_record_with_arguments_shows_its_count(make_logger, capsys):
    """The count replaces the message and its "%" arguments"""

    bus = Bus()
    handler = LoggingHandlerMQTT(bus, TOPIC, "all")
    handler.repeated_period = 60
    logger = make_logger(handler)

    logger.info("Frame rate %s", 29.9)
    logger.info("Frame rate %s", 29.9)
    handler.record_time -= 61          # the period ends
    logger.info("Frame rate %s", 29.9)

    assert len(bus.published) == 2
    assert bus.published[0].endswith("Frame rate 29.9")
    assert bus.published[1].endswith("Repeated message count: 2")
    output = capsys.readouterr()
    assert output.out.endswith("Repeated message count: 2\n")
    assert output.err == ""            # no TypeError from logging

def test_melbourne_and_london(zone, make_logger):
    """One record on the bus, and the correct local time in two zones"""

    bus = Bus()
    handler = LoggingHandlerMQTT(bus, TOPIC, "true")
    make_logger(handler)
    handler.handle(event())
    record = bus.published[0]

    zone(MELBOURNE)
    assert display_log_record(record).startswith(
        "2026-12-29 04:35:22.897 AEDT ")
    zone(LONDON)
    assert display_log_record(record).startswith(
        "2026-12-28 17:35:22.897 GMT ")

# --------------------------------------------------------------------------- #

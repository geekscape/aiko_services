#!/usr/bin/env python3
#
# Aiko Services tests: UTC ISO 8601 date/time conversion
# ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
# "Z" and "+00:00" are the same zone, and an offset other than zero is
# converted, not replaced.  Every test pins the zone with TZ.

import os
import time

import pytest

from aiko_services.main.utilities import (
    display_log_record, utc_iso_to_datetime, utc_iso_to_local
)

MELBOURNE = "Australia/Melbourne"
TOKYO = "Asia/Tokyo"                   # JST, +09:00, and no daylight saving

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

def test_z_is_utc(zone):
    zone(TOKYO)

    local = utc_iso_to_local("2026-11-05T06:20:00.123456+00:00")

    assert local == "2026-11-05 15:20:00"
    assert utc_iso_to_local("2026-11-05T06:20:00.123456Z") == local

def test_an_offset_is_converted(zone):
    zone(TOKYO)

    assert utc_iso_to_local("2026-11-05T08:20:00+02:00") ==  \
           utc_iso_to_local("2026-11-05T06:20:00+00:00")
    assert utc_iso_to_local("2026-11-05T08:20:00+02:00") ==  \
        "2026-11-05 15:20:00"

def test_z_with_no_fraction():
    assert utc_iso_to_datetime("2026-11-05T06:20:00Z") ==  \
           utc_iso_to_datetime("2026-11-05T06:20:00+00:00")

def test_the_end_of_daylight_saving(zone):
    """Two records one hour apart have the same local clock time"""

    zone(MELBOURNE)
    first = "2027-04-03T15:30:00.000000+00:00     INFO  RECORDER text"
    second = "2027-04-03T16:30:00.000000+00:00     INFO  RECORDER text"

    assert first.split()[0] != second.split()[0]
    assert display_log_record(first) ==  \
        "2027-04-04 02:30:00.000 AEDT     INFO  RECORDER text"
    assert display_log_record(second) ==  \
        "2027-04-04 02:30:00.000 AEST     INFO  RECORDER text"
    assert utc_iso_to_datetime(second.split()[0]).timestamp() -  \
           utc_iso_to_datetime(first.split()[0]).timestamp() == 3600

# --------------------------------------------------------------------------- #

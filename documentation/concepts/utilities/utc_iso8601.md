---
title: UTC ISO 8601 utility
description: Conversions between epoch seconds, Python datetime, UTC
  ISO 8601 strings and local time — the framework's timestamp vocabulary
type: concept
audience: [developers]
status: work-in-progress
ste: adapted
source:
  - src/aiko_services/main/utilities/utc_iso8601.py
related: [design_overview, pipeline, recorder]
version: "0.6"
last_updated: 2026-12-29
---

# UTC ISO 8601 utility

## Overview

Source code: [`src/aiko_services/main/utilities/utc_iso8601.py`](../../../src/aiko_services/main/utilities/utc_iso8601.py)

This module is the framework's timestamp vocabulary: conversions between
seconds-since-epoch, Python `datetime` values, UTC
[ISO 8601](https://en.wikipedia.org/wiki/ISO_8601#Combined_date_and_time_representations)
strings (`yyyy-mm-ddThh:mm:ss.ssssss+00:00`) and local time. It follows
the modern timezone-aware idiom — `datetime.now(tz=timezone.utc)` — and
deliberately avoids the deprecated `utcnow()` / `utcfromtimestamp()`.

**Why to use it**: consistent, human-readable timestamps in shared
state, log records and diagnostics. The data has UTC, and a person reads
local time. [Pipeline](../pipeline.md) stamps its lifecycle
and frame diagnostics this way:

```python
# src/aiko_services/main/pipeline.py
self.share["lifecycle"] = {
    "time": local_iso_now(), "latest_frame_id": frame_id}
```

## For application developers

### Command-line usage

There is no CLI and no `__main__` block. The usage header at the top of
the source file doubles as an interactive `python3` session walkthrough.

### Public API

```python
__all__ = [
   "datetime_epoch", "datetime_now_utc_iso",
   "display_log_record", "display_time",
   "epoch_to_utc_iso", "local_iso_now", "utc_iso_since_epoch",
   "utc_iso_to_datetime", "utc_iso_to_local"
]
```

Working functions (verified against the implementation):

```python
from aiko_services.main.utilities import *

datetime_now_utc_iso()   # '2026-07-05T01:03:16.091619+00:00'  (UTC, aware)
epoch_to_utc_iso(1.0)    # '1970-01-01T00:00:01.000000+00:00'
local_iso_now()          # '2026-07-05 11:03:16'  (local wall clock, 19 chars)
datetime_epoch()         # (datetime(1970, 1, 1), '1970-01-01T00:00:00.000000')
utc_iso_to_datetime('2024-10-29T11:31:22+10:00')   # aware datetime
utc_iso_since_epoch('1970-01-01T00:00:01Z')        # 1.0
utc_iso_to_local('1970-01-01T00:00:01+00:00')      # '1970-01-01 10:00:01' AEST
```

Notes on formats:

- `datetime_now_utc_iso()` and `epoch_to_utc_iso()` return **aware** UTC
  strings ending in `+00:00`. `epoch_to_utc_iso()` always includes six
  digits for the fraction, thus its string has 32 characters. (The usage
  comments in the source show the older offset-less form — the code has
  since moved on. Trust the `+00:00` form.)
- `local_iso_now()` returns a *space-separated*, second-resolution local
  time (`"yyyy-mm-dd hh:mm:ss"`) — the form used in Pipeline `share[]`
  diagnostics.
- `utc_iso_to_datetime()` accepts `Z` or an offset, with or without a
  fraction. A string with no offset, for example
  `1970-01-01T00:00:01`, raises `ValueError` (see limitations).
- `utc_iso_to_local()` converts the offset of its input to local time.

### Display functions

A tool uses these functions for a date/time that a person reads. Local time
is the default. `utc=True` returns the value as it is stored.

```python
display_time('2026-12-28T17:35:22.897123+00:00')
#   '2026-12-29 04:35:22 AEDT'
display_time('2026-12-28T17:35:22.897123+00:00', milliseconds=True)
#   '2026-12-29 04:35:22.897 AEDT'
display_log_record('2026-12-28T17:35:22.897123+00:00 INFO text')
#   '2026-12-29 04:35:22.897 AEDT INFO text'
```

- `display_time()` changes a value only when all of it is a date/time with
  an offset. It returns each other value with no change.
- The milliseconds are truncated, not rounded.
- `display_log_record()` converts only the first field of a log record. The
  text after that field stays exactly as it was, with its spaces, tabs and
  new lines. A record that does not start with a date/time with an offset is
  returned with no change.

## For framework developers (internals)

### Design

```
  epoch seconds ──epoch_to_utc_iso()──────────► UTC ISO string (+00:00)
        ▲                                            │
        └──utc_iso_since_epoch()─────────────────────┤
                                                     │utc_iso_to_datetime()
  local "y-m-d h:m:s" ◄──utc_iso_to_local()──────────┤   (strptime, two
        ▲                                            ▼    formats)
        └──local_iso_now()◄──datetime_now_utc_iso()  datetime (aware)

  UTC ISO string ──display_time()────────► local date/time with its zone
  log record ──display_log_record()──────► the same record, local time
```

Pure functions over the standard `datetime` module — no external
dependencies, no state. The design choice worth knowing:
`utc_iso_to_datetime()` uses `strptime`, and selects one of two formats by
the presence of a fraction. `datetime.fromisoformat()` reads `Z` only from
Python 3.11, and Python 3.9 is the oldest version that this framework
supports.

### CRC card

The module is purely functions. One row describes the module itself:

| Class | Responsibilities | Collaborators |
|-------|------------------|---------------|
| `utc_iso8601` (module) | Produce UTC ISO 8601 timestamps (now / from epoch); convert UTC ISO strings to `datetime` and to local wall-clock strings; convert a date/time or a log record for display | `datetime` (standard library); [Pipeline](../pipeline.md) (`local_iso_now()` in `share[]` diagnostics); [Logger](logger.md) (the time of a log record) |

## Current limitations and roadmap

The source has no `To Do` list. Known defects and gaps:

- `utc_iso_to_datetime()`, `utc_iso_to_local()` and
  `utc_iso_since_epoch()` reject a string with no offset (for example,
  `1970-01-01T00:00:01`), contrary to the usage examples in the source
- The usage header predates timezone-aware output — some of its expected
  values lack the `+00:00` suffix that the functions produce
- `datetime.fromisoformat()` can replace `strptime` when Python 3.11 is
  the oldest supported version
- The unit tests do not examine `datetime_epoch()`

## Related concepts

- [Pipeline](../pipeline.md) — stamps lifecycle/frame diagnostics with
  `local_iso_now()`
- [Logger](logger.md) — the time of a log record
- [Recorder](../recorder.md) — timestamped event capture
- [System utility](system.md) — uptime and memory, the other
  "observability primitives" module

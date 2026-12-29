# Playbook E1: UTC log records at the source

**Status:** Waits for the project lead's approval. **Model:** Sonnet 5.6.
**Review:** Opus 5.6. **Needs:** E0. Read
[the common steps](playbook_common.md) first.

**Result.** Each log record on the bus starts with a UTC time. A person sees
local time on the console and in the Dashboard, or UTC with `--utc`.

## 1. Statements to make sure of first

| Statement | Where |
|---|---|
| `get_logger()` sets one `logging.Formatter` on the handler that it gets | `utilities/logger.py` |
| `LoggingHandlerMQTT.emit()` prints the same text that it publishes | `utilities/logger.py` |
| Records from before the connection wait in `ring_buffer` as text | `utilities/logger.py` |
| `display_time()` shows whole seconds, and changes a value only when all of it is a date/time with an offset | `utilities/utc_iso8601.py` |
| `utc_iso_to_datetime()` reads only a time of 25 characters, or one with a fraction and an offset. `Z` with no fraction fails | `utilities/utc_iso8601.py` |
| `utc_iso_to_local()` replaces the offset with UTC, and does not convert it | `utilities/utc_iso8601.py` |
| `LogUI._topic_log_handler()` keeps the payload as it arrived, and `set_display_utc()` has the `--utc` option | `ide/tui/dashboard/frames.py` |

## 2. Tasks

Paths are relative to `src/aiko_services/`. Unit tests are in `tests/unit/`.

| Task | Files | Tests, and what each asserts |
|---|---|---|
| T1.1 `utc_iso_to_local()` | `main/utilities/utc_iso8601.py` | `test_utc_iso8601.py`, new. `test_z_is_utc`: `Z` and `+00:00` give the same local time. `test_an_offset_is_converted`: `+02:00` gives the same moment as its UTC form. `test_z_with_no_fraction` |
| T1.2 Log formatter | `main/utilities/logger.py` | `test_logger.py`, new. `test_the_bus_gets_utc`: the published record starts with a time that `utc_iso_to_datetime()` reads, and it is the time of the event. `test_the_console_gets_local_time`. `test_a_record_that_waited_keeps_its_time`: publish 2 s later. `test_the_fraction_is_always_there`: an event at a whole second has 32 characters |
| T1.3 `display_time()`, `display_log_record()` | `main/utilities/utc_iso8601.py`, `main/utilities/__init__.py` | `test_display_time.py`. `test_milliseconds`. `test_the_default_does_not_change`. `test_only_the_first_field_changes`: spaces, tabs and new lines after it stay. `test_a_record_with_no_time_is_not_changed`: a traceback, an old local time, and empty text |
| T1.4 Dashboard | `ide/tui/dashboard/frames.py`, `ide/tui/dashboard/recorder_plugin.py` | `test_dashboard.py`, `test_recorder_plugin.py`. `test_the_log_page_shows_local_time`, `test_the_log_page_shows_utc_when_asked`, and the same two for the Recorder page |
| T1.5 Two time zones | `test_logger.py`, `test_utc_iso8601.py`. Documents: `concepts/utilities/logger.md`, `concepts/utilities/utc_iso8601.md` | `test_melbourne_and_london`: one record, two correct local times. `test_the_end_of_daylight_saving`: two records one hour apart are different in UTC. Set `TZ`, call `time.tzset()`, and put the old value back |
| T1.6 Test helper | `tests/integration/mqtt_server.py`, new | `test_mqtt_server_helper.py`, new. `test_a_private_server`: the port is not 1883. `test_only_its_own_processes_stop`. `test_no_process_stays` |

The helper has the common parts of `test_registrar_election.py` and
`test_mqtt_reconnect.py`. Do not change these two tests in this Epic.

## 3. Proof

```bash
PYTHONPATH=src python -m pytest src/aiko_services/tests/unit/test_utc_iso8601.py src/aiko_services/tests/unit/test_logger.py src/aiko_services/tests/unit/test_display_time.py -q
```

Expected: all pass. Then start a Service on a private MQTT server, and look at
its log topic with `mosquitto_sub`. The first field ends with `+00:00`. The
console of the Service shows local time.

## 4. Traps

- `logger.py` is a low-level module. An import of `aiko_services.main` at the
  top can make an import loop. Look at how it imports `utilities` today.
- `datetime.isoformat()` omits a zero fraction. Use
  `isoformat(timespec="microseconds")`.
- `_repeated_record()` changes `record.msg`. The second format of a record must
  not count it again.
- Python 3.9 is the oldest version. `datetime.fromisoformat()` reads `Z` only
  from 3.11.
- Search all of `src/` for code that reads the time at the start of a log
  record, for example with the old form `%Y-%m-%d_%H:%M:%S`.

## 5. Not in this Epic

- A log topic for each Service (E11)
- A version for log records (T11.7)
- The storage of any record (E3)

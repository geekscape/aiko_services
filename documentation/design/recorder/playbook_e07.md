# Playbook E7: Dashboard log view

**Status:** Waits for the project lead's approval. **Model:** Opus 5.6.
**Review:** Opus 5.6, in a new session. **Needs:** E3, E5. Read
[the common steps](playbook_common.md) first.

**Result.** The Log page shows earlier and live log records for one Service or
many, in one order, also for Services that are gone. With no Recorder, it
operates as today and says so.

## 1. Statements to make sure of first

| Statement | Where |
|---|---|
| `LogUI` uses `.../0/log` for each Service, and adds one handler for each Service of a process | `ide/tui/dashboard/frames.py` |
| `L` needs a highlighted Service, and ignores the marked ones in `selected_services` | `ide/tui/dashboard/dashboard.py` |
| `_history_widget` has no `on_change`, and its records do not show times | `ide/tui/dashboard/dashboard.py` |
| `_service_frame_stop()` runs only on `D` | `ide/tui/dashboard/frames.py` |
| A resize raises `ResizeScreenError`, and `main()` makes each page again | `ide/tui/dashboard/dashboard.py` |
| `ListRequest` discards a reply that is not complete, and uses one topic for all requests | `ide/tui/dashboard/frames.py` |
| `main/log_model.py` has the merge class of T3.9 | `main/log_model.py` |

## 2. Tasks

Paths are relative to `src/aiko_services/`. Unit tests are in `tests/unit/`.

| Task | Files | Tests, and what each asserts |
|---|---|---|
| T7.1 One teardown path | `ide/tui/dashboard/frames.py`, `ide/tui/dashboard/dashboard.py`, each page that has a `_service_frame_stop()` | `test_dashboard.py`. `test_teardown_on_quit`, `test_teardown_on_resize`, `test_teardown_on_a_crash`: no message handler of the page stays. `test_teardown_two_times` is safe |
| T7.2 Discovery | `ide/tui/dashboard/dashboard.py` | `test_dashboard_recorder.py`, new. `test_a_recorder_from_before_the_dashboard`, `test_a_recorder_from_after_it`, `test_a_recorder_that_restarts`, `test_the_registrar_stops`, `test_two_recorders`, `test_a_resize_adds_no_handler` |
| T7.3 Log model | `main/log_model.py` | `test_log_model.py`. `test_earlier_and_live_records`: no duplicates. `test_two_equal_records_stay_two`. `test_a_part_of_a_reply_is_kept`. `test_order_over_topics`. `test_records_before_the_last_ended_mark`. `test_the_limits` |
| T7.4 Log page | `ide/tui/dashboard/frames.py`, `ide/tui/dashboard/dashboard.py` | `test_dashboard_log.py`, new. `test_none_marked_uses_the_highlighted_one`, `test_many_marked`, `test_two_services_of_one_process`: one subscription and one request. `test_the_label_names_the_other_services` |
| T7.5 History pane | `ide/tui/dashboard/dashboard.py` | `test_dashboard_log.py`. `test_mark_a_service_that_is_gone`, `test_the_times_are_local`, `test_times_that_are_not_known` |
| T7.6 Options and text | `ide/tui/dashboard/dashboard.py`, `ide/tui/dashboard/frames.py`, `concepts/dashboard.md` | `test_dashboard_log.py`. `test_the_count_and_duration_keys`, `test_the_help_names_each_key`, `test_the_label_for_no_recorder`, `test_the_label_for_no_reply`, `test_the_label_for_a_part_of_a_reply` |

## 3. Proof

```bash
PYTHONPATH=src python -m pytest src/aiko_services/tests/unit -q -k "dashboard or log_model or plugin"
```

Expected: all pass. The tests that draw on a terminal are not skipped. Then the
project lead uses the page with this list:

1. Start a Service, let it log, and start the Dashboard. `L` shows the earlier
   records, then live ones.
2. Mark three Services, two of them in one process. Each record is shown one
   time.
3. Stop a Service, and select it in the History pane. Its records are shown.
4. Kill the Recorder. The label changes in 5 s, and live records continue.
   Start it again. The label names the new one.
5. Change the size of the terminal ten times. No record is shown two times.

## 4. Traps

- Start discovery one time, for the Dashboard and not for a page. Make the
  `ServicesCache` first, because `do_discovery()` can make one with no history.
- A handler that is added after the cache is ready does not get a Recorder that
  is already registered. Look in the directory too.
- Handlers run on the message thread. They only keep the result, and the page
  reads it when it draws.
- `asciimatics` hides what does not fit, and gives no error. A `Text` widget
  with no value raises an error on its first draw.
- Subscribe to the live topic first, and then ask the Recorder.
- `test_teardown` for other pages: the power manager and the Display pages use
  the same hooks.

## 5. Not in this Epic

- A log topic for each Service (E11). Records of one process stay together
- The page of the Recorder (E9)
- The Dashboard as a Service (section 9, item 14, of the plan)

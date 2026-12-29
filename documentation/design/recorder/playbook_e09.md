# Playbook E9: Recorder Dashboard page

**Status:** Waits for the project lead's approval. **Model:** Opus 5.6.
**Review:** The project lead approves the mock, and then the page. **Needs:**
E7, E8. Read [the common steps](playbook_common.md) first.

**Result.** A person selects the Recorder, and in 5 s knows if it stores all
records, and if not, why. The page has four views, live charts, and control.

## 1. Statements to make sure of first

| Statement | Where |
|---|---|
| `RecorderPage` decides with no screen, and `RecorderFrame` draws | `ide/tui/dashboard/recorder_plugin.py` |
| `ChartWidget` uses names of `PowerManagerPage`, for example `page.buckets()` and `page.window()` | `actors/power_manager/dashboard_plugin.py` |
| `PowerManagerPage` keeps the zoom, the window and the samples | `actors/power_manager/dashboard_plugin.py` |
| `draw_frame()` draws a page on a real terminal, and cannot send keys yet | `tests/unit/dashboard_screen.py` |
| The help text says that `R` keeps the stored records (T3.9 corrected it) | `ide/tui/dashboard/recorder_plugin.py` |

## 2. Tasks

Paths are relative to `src/aiko_services/`. Unit tests are in `tests/unit/`.

| Task | Files | Tests, and what each asserts |
|---|---|---|
| T9.1 Mock | `documentation/design/recorder/recorder_page_mock.md`, new | None. Each view at 80 by 24 and at 132 by 43. Stop for the project lead's approval |
| T9.2 `RecorderPage` | `ide/tui/dashboard/recorder_plugin.py` | `test_recorder_plugin.py`. One test for each status rule, and one for their order. `test_a_restart_gives_no_rate_and_a_gap`. `test_an_absent_value_is_a_dash`. `test_an_old_sample_is_no_data`. `test_no_clock_is_compared`: a Recorder clock that is wrong by one hour changes nothing |
| T9.3 Chart | `ide/tui/dashboard/chart.py`, new. `actors/power_manager/dashboard_plugin.py` | `test_dashboard_chart.py`, new: `test_series_and_panels_are_arguments`. `test_power_manager_dashboard.py` passes, and what it asserts does not change |
| T9.4 `RecorderFrame` | `ide/tui/dashboard/recorder_plugin.py` | `test_recorder_plugin.py`. Draw each view at both sizes, with values and with an empty shared state. `test_nothing_is_cut`: the last line of each view is on the screen. `test_the_help_names_every_key_the_page_takes` exists already |
| T9.5 Control | `ide/tui/dashboard/recorder_plugin.py` | `test_recorder_plugin.py`. `test_applied`, `test_not_applied_after_5_s`, `test_the_dialog_refuses`, `test_the_ranges_come_from_the_recorder`, `test_stop_asks_first` |
| T9.6 A person | `concepts/recorder.md`, `concepts/dashboard_plugin.md` | The list of section 3 |

## 3. Proof

```bash
PYTHONPATH=src python -m pytest src/aiko_services/tests/unit/test_recorder_plugin.py src/aiko_services/tests/unit/test_dashboard_chart.py src/aiko_services/tests/unit/test_power_manager_dashboard.py -q
```

Expected: all pass, and none is skipped. Then the project lead uses the page:

1. With a Recorder that operates normally: `OK`, and rates that change.
2. With `storage_free` set to 99: `FAULT` and the reason. Set it to 10 again:
   `WARNING`, and after one minute `OK`.
3. Kill the Recorder, and start it again: `NO DATA`, then a gap in the chart.
4. Change `metrics_period` to 5: `waiting`, then `applied`.
5. The five questions of section 4.14 of the plan each have an answer on the
   page in 5 s.

## 4. Traps

- `asciimatics` hides what does not fit, and gives no error.
- The Dashboard makes each page again on a resize. Keep the samples outside of
  the frame.
- Use the `ECConsumer` of the Dashboard, and do not make a second one.
- Use `FormFrame` for a dialog with more than one field.
- Color is never the only sign. Use ASCII characters for a bar.
- Keep the change to the power manager page small. Its tests are the proof.

## 5. Not in this Epic

- Charts of values from before the page opened, alarms, and many Recorders on
  one page (section 9, item 15, of the plan)
- To stop or start the Recorder process

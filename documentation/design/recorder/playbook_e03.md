# Playbook E3: the Recorder persists and restores log records

**Status:** Approved 2026-12-30. T3.1 to T3.10 are done and merged. T3.11 and
T3.12 are done on the development Mac. Their parts on a Raspberry Pi wait for
the host from the project lead (section 6). **Model:** Opus 5.6.
**Review:** Opus 5.6, in a new session. **Needs:** E1, E2. Read
[the common steps](playbook_common.md) first.

**Result.** `recorder:1`. The Recorder keeps log records on disk, and gives
them to a client. `aiko_recorder` has the sub-commands `run`, `exit`, `list`,
`read` and `doctor`. The contract is in
[recorder.md](../../concepts/recorder.md), "Specification". Opus stops after
each task.

## 1. Statements to make sure of first

| Statement | Where |
|---|---|
| `remove_message_handler()` uses a topic name as the index of the wildcard list, which raises `TypeError` | `main/process.py` |
| `on_message_queue_handler()` calls the handlers of each filter that agrees, so two filters give one message two times | `main/process.py` |
| `topic_matcher()` compares only the first and last levels of a `+` filter | `main/process.py` |
| The allow list comes from `interface_functions(Recorder)`, without `recorder_handler`. Its argument `extra` adds `set_log_level` and `stop` by default | `main/recorder.py` |
| `Service.stop()` calls `aiko.process.terminate()`, and `run()` then returns | `main/service.py`, `main/process.py` |
| `ECProducer.update()` accepts a name of two parts at most | `main/share.py` |
| `do_request()` waits for N messages after `(item_count N)`. A `response` with no `item_count` before it gives a complete and empty reply | `main/discovery.py` |

## 2. Tasks

Paths are relative to `src/aiko_services/`. Unit tests are in `tests/unit/`,
and integration tests in `tests/integration/`.

| Task | Files | Tests, and what each asserts |
|---|---|---|
| T3.1 `remove_message_handler()` | `main/process.py` | `test_process_message_handler.py`, new. `test_remove_a_wildcard`, `test_remove_a_binary_topic`, `test_a_message_after_the_removal_is_ignored`, `test_a_second_handler_stays`, `test_add_again_after_the_removal`. `test_recorder.py`: `test_overlapping_filters_store_a_record_one_time` |
| T3.2 `recorder:1` | `main/recorder.py` | `test_recorder.py`. `test_the_protocol_is_version_1`, `test_the_allow_list`: `exit` is on it and `stop` is not. Only functions that exist are on it. `test_exit_is_a_normal_stop`, `test_record_stop_keeps_the_stored_records` |
| T3.3 Write and restore | `main/recorder.py` | `test_recorder_restore.py`, new. `test_records_are_there_after_a_start`. `test_the_restore_at_start_has_a_bound`: 8 files at most. `test_low_space_stops_storage_and_starts_it_again`: change `storage_free`. `test_a_disk_fault_does_not_stop_the_recorder`. `test_no_store_operates_as_before`. `test_a_second_recorder_does_not_start`. `test_sigterm_is_a_normal_stop`: the last line is a `stop` mark. `test_a_copy_of_a_store_is_refused`. `test_a_moved_store_operates_after_root_is_changed` |
| T3.4 Two times | `main/recorder.py` | `test_recorder_restore.py`. `test_the_arrival_time_is_stored`. `test_the_time_of_the_sender_stays_in_the_text`, exactly as it arrived |
| T3.5 `read` and `list` | `main/response.py` (new, the sender and the reader of replies, D36), `main/record_store.py` and its tests (`list()` becomes `read()`, D35), `main/recorder.py`, `main/discovery.py` (one correction) | `test_response.py`, new. `test_the_reader_keeps_the_part_that_arrived`, `test_a_lost_item_count_is_not_an_empty_reply`, `test_a_late_message_is_ignored`. `test_recorder_requests.py`, new. `test_read_with_each_limit`, `test_reply_limit_changes_while_it_operates`, `test_a_filter_with_wildcards`, `test_records_that_wait_are_in_the_reply`, `test_list_the_sources`. `test_a_refused_request_gets_item_count_0`: one case for each reason of the contract. `test_discovery.py`: `test_a_response_before_item_count_is_not_a_reply`, `test_a_lost_response_ends_in_the_timeout` |
| T3.6 Shared variables | `main/recorder.py` | `test_recorder_restore.py`. `test_each_state`, one case for each value of `storage.state`. `test_a_write_to_a_state_variable_has_no_effect`. `test_a_parameter_out_of_range`. `test_a_value_that_is_not_available_is_absent` |
| T3.7 Form of a reply | `main/recorder.py` | `test_recorder_requests.py`. `test_difficult_text_in_a_reply`: a colon at the end, quotes, new lines, parentheses, empty. `test_64_records_in_each_message`. `test_one_large_record_is_one_message`. Integration, `test_recorder_mqtt.py`, new: `test_a_receiver_that_stops_for_1_s_gets_4096_records` |
| T3.8 End marks | `main/recorder.py` | `test_recorder_restore.py`. `test_an_absent_makes_an_ended_mark`. `test_two_processes_with_one_topic_path`. `test_an_absent_of_a_topic_that_is_not_recorded` makes no mark |
| T3.9 Command line | `main/recorder.py`, `main/recorder_cli.py` (new), `main/log_model.py` (new, the merge class), `pyproject.toml` if the entry point moves, `ide/tui/dashboard/recorder_plugin.py` (text only), `concepts/recorder.md` | `test_recorder_cli.py`, new: each option, the seven earlier forms of the command, and `test_no_command_uses_the_store_without_b`, which makes each open of the store an error. `test_a_timeout_shows_the_part_that_arrived`: the first, a middle and the last message are lost. The exit status is 1. `test_log_model.py`, new: merge, duplicates that are equal records, order. `test_topic_filter.py`, new: the MQTT rules for `+` and `#`. Integration: `test_follow_while_files_close` |
| T3.10 `doctor` | `main/recorder_cli.py` | `test_recorder_doctor.py`, new. One test for each line of the table in section 4.16. `test_the_exit_status`. `test_doctor_changes_nothing` |
| T3.11 Abrupt stops | `tests/integration/test_recorder_abrupt_stop.py`, new | `test_sigkill_at_random_times`: 200 stops, and each confirmed record is there. On a Raspberry Pi, a script for 20 power removals |
| T3.12 Measurements | `tests/performance/recorder_performance.py`, new | A table: rate, memory, disk use, flush time, start time, size of the summary, a read of a source with few records |

## 3. Proof

```bash
PYTHONPATH=src python -m pytest src/aiko_services/tests/unit -q -k "recorder or log_model or topic_filter or message_handler"
```

```bash
PYTHONPATH=src python -m pytest src/aiko_services/tests/integration/test_recorder_mqtt.py src/aiko_services/tests/integration/test_recorder_abrupt_stop.py -q
```

Expected: all pass, and none is skipped. Then, on a private MQTT server: start
a Recorder and a Service that logs, kill the Recorder by its process id, and
start it again. `aiko_recorder read` shows the records from before, and one
`abrupt stop` line. `aiko_recorder doctor` ends with status 1, because of the
abrupt stop, and shows no `FAULT`.

## 4. Traps

- `SIGTERM` ends a Python process with no cleanup, unless the Recorder has a
  handler for it. The ProcessManager and `respawn.sh` use `SIGTERM`.
- An SD card that is read on a different computer has a `.root` that leads to a
  different path. Examine the store on the Raspberry Pi. Do not change `.root`
  on the card.
- `exit` is a function of the `Recorder` Interface, as in `ProcessManager`. Use
  `interface_functions(Recorder, extra=("set_log_level",))`, so that `stop`
  is not on the allow list. Do not change `FUNCTIONS_FRAMEWORK`: the other
  Actors use it.
- In `do_request()`, correct only the `response` with no `item_count`. The other
  corrections are section 9, item 20, of the plan.
- `respawn.sh` starts the Recorder again after each exit, also a normal one.
- The Recorder records its own log. Limit the rate of its fault reports.
- `mqtt.publish()` waits up to 2 s when there is no connection. Examine the
  connection state first.
- A value from a client arrives as text.
- `remove_timer_handler()` removes the first timer with an equal handler. Use
  one function for each timer.
- `mosquitto` drops messages for a slow receiver, and only its own log says so.
- Ask the project lead for the Raspberry Pi before T3.11. `aiko01` has a
  production account that no test uses.
- If the usual flush is longer than 50 ms on the SD card, stop and report. The
  plan has the response, a writer thread.

## 5. Not in this Epic

- The function `add`, and the kind `history` (E5)
- `update` and `redact`, the sub-command `add`, and `--allow_change` (E6)
- `do_request()`, `ECConsumer`, `ServicesCache` and `ListRequest` do not change
  to `main/response.py` (section 9, item 26, of the plan)
- Metrics other than `metrics.pending` and `metrics.not_stored` (E8)
- A log topic for each Service (E11)

## 6. The Raspberry Pi parts of T3.11 and T3.12

The project lead names the host, and agrees to 20 removals of its power. The
host needs `mosquitto`, this source code and its Python environment. The store
is a new directory on the SD card. The MQTT server is a private one, so no
other Service of the host is in the test.

1. Measure, on the host:

```bash
PYTHONPATH=src python src/aiko_services/tests/performance/recorder_performance.py --directory "$HOME"
```

2. Remove the power 20 times. Start this on a different computer, which keeps
   the list of confirmed records. It says when to remove the power:

```bash
PYTHONPATH=src python src/aiko_services/tests/chaos/recorder_power_removal.py control --host USER@HOST --python PYTHON --source SOURCE --store STORE
```

3. Run `aiko_recorder doctor --store file:STORE` on the host. `WARNING` lines
   for the abrupt stops are correct.

The Epic is done when these two results are correct:

- The last line of step 2 is `PASS`.
- The median time of each flush in step 1 is 50 ms or less. If it is longer,
  stop and report.

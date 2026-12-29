# Playbook E5: Registrar history

**Status:** Waits for the project lead's approval. **Model:** Opus 5.6.
**Review:** Opus 5.6, in a new session. **Needs:** E3, E4. Read
[the common steps](playbook_common.md) first.

**Result.** `registrar:3`. The Registrar stores each removal in the Recorder,
and restores its history from it. The contract is in
[registrar.md](../../concepts/registrar.md), "Specification". Opus stops after
each task.

## 1. Statements to make sure of first

| Statement | Where |
|---|---|
| `time_add` and `time_remove` are `time.monotonic()` | `main/registrar.py`, `service_add()`, `service_remove()` |
| `services_history()` makes its payload with an f-string, and not with `generate()` | `main/registrar.py` |
| `ServicesCache` asks for history first, and then for the Services. It never asks for history again | `main/share.py` |
| `ServicesCache` adds each history reply to the history that it has | `main/share.py` |
| `_history.append()` on a full `deque` removes the newest record, which is at the left | `main/share.py` |
| `do_discovery()` always makes a `ServiceDiscovery(aiko.process)` | `main/discovery.py` |
| A client reports a different Registrar version, and still registers | `main/process.py`, `on_registrar()` |

## 2. Tasks

Paths are relative to `src/aiko_services/`. Unit tests are in `tests/unit/`.

| Task | Files | Tests, and what each asserts |
|---|---|---|
| T5.1 UTC history | `main/registrar.py` | `test_registrar.py`. `test_history_times_are_utc`, `test_history_uses_generate`: a tag with a space stays one tag. `test_list_history_shows_local_time`, `test_list_history_utc` |
| T5.2 `store`, and the kind `history` in the Recorder | `main/recorder.py` | `test_recorder_requests.py`. `test_store_is_on_the_allow_list`. `test_store_replies_after_the_flush`. `test_the_same_key_again_has_no_effect`. `test_records_in_a_different_order`. `test_more_than_64_records_are_refused`. `test_store_for_log_is_refused`. `test_the_keys_in_memory_have_a_bound`. `test_the_keys_are_loaded_at_start` |
| T5.3 Local discovery | `main/discovery.py`, `main/registrar.py` | `test_discovery_local.py`, new. `test_the_same_calls_from_both_sources`: the same events give the same handler calls. `test_the_default_does_not_change`. `test_a_service_that_is_already_registered_is_found` |
| T5.4 Store and restore | `main/registrar.py` | `test_registrar_history.py`, new. `test_one_service_is_one_record_after_a_demotion`. `test_the_first_removal_goes_immediately`. `test_later_removals_go_together`. `test_no_reply_then_one_more_try`. `test_a_part_of_a_reply_is_no_reply`. `test_restore_asks_again_each_60_s`: a later Recorder start is not necessary. `test_records_wait_for_the_next_recorder`. `test_each_60_s`. `test_a_change_of_each_parameter`. `test_only_the_primary_asks`. `test_a_late_reply_after_a_demotion_is_ignored` |
| T5.5 Recorder follows the primary | `main/recorder.py` | `test_recorder_restore.py`. `test_it_follows_only_the_primary`. `test_the_variable_registrar_is_absent_with_no_primary` |
| T5.6 `ServicesCache` | `main/share.py`, `concepts/share.md` | `test_share.py`. `test_services_come_first`. `test_one_lost_history_message`: all Services are known. `test_no_duplicates_after_a_new_registrar`. `test_sync_history_asks_again`. `test_a_full_history_loses_the_oldest`. `test_registrar_2_times_are_not_known` |
| T5.7 Integration | `tests/integration/test_registrar_history.py`, new | `test_kill_and_start_each_one`, for the Registrar and the Recorder, in both orders. `test_promote_a_secondary`. `test_demote_a_primary`. `test_a_removal_is_stored_within_removal_time` |
| T5.8 `registrar:3` | `main/registrar.py`, `main/process.py` | `test_registrar.py`. `test_a_version_2_service_with_a_version_3_registrar`, and the opposite: each one registers, and one error is in the log |
| T5.9 Shared variables | `main/registrar.py` | `test_registrar_history.py`. One test for each variable of section 6.2 of the record form. `test_recorder_is_absent_when_there_is_none` |

## 3. Proof

```bash
PYTHONPATH=src python -m pytest src/aiko_services/tests/unit -q -k "registrar or share or discovery or recorder"
```

```bash
PYTHONPATH=src python -m pytest src/aiko_services/tests/integration/test_registrar_history.py src/aiko_services/tests/integration/test_registrar_demotion.py -q
```

Expected: all pass, and none is skipped. Then, on a private MQTT server: start
a Registrar, a Recorder and a Service. Stop the Service, kill the Registrar by
its process id, and start a new one. `aiko_registrar list --history` shows the
Service with its correct times.

## 4. Traps

- The version, the `Protocol` list, the documents and the tests change in one
  pull request with the behavior.
- A `ServiceFilter` compares the complete protocol. Ask for `recorder:1`.
- `do_discovery()` finds the Registrar's `recorder` from its own directory. No
  message goes to the MQTT server and back.
- The reply to `store` is `(item_count 1)` and one message with the count.
- A handler that is added late does not get Services that are already
  registered.
- `do_request()` does not remove its handler. Each request has a topic of its
  own.
- The live `remove` has no times (D1). The history record gives them later.
- The Registrar is a Service and not an Actor. It has no mailbox, so all its
  state changes stay on the event-loop thread.

## 5. Not in this Epic

- Services that die while no Registrar operates (section 9, item 12, of the
  plan)
- History that a secondary holds
- History of any other Service

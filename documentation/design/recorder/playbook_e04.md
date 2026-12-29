# Playbook E4: each Service follows the current primary

**Status:** Waits for the project lead's approval. **Model:** Opus 5.6.
**Review:** Fable 5.2 reviews the design before any code. **Needs:** E0. Read
[the common steps](playbook_common.md) first.

**Result.** After an election, one Registrar is the primary, and each
`ServicesCache` follows it. This Epic has the highest risk, because each
Service depends on the Registrar. Opus stops after each task.

## 1. Before any code

Write the design in the pull request, and give it to Fable 5.2. It answers:

1. The new transition, the timer, and what occurs if the announcement changes
   again in that second.
2. The change of the MQTT will. The connection ends and starts again. Which
   messages can be lost in that time, and what does each Service see?
3. How a `ServicesCache` changes from one Registrar to the other: its requests
   that wait, its handlers, and the `add` and `remove` calls that its clients
   get.
4. A restart of the MQTT server, with and with no retained messages.
5. A Registrar of version 2 with one that has this correction.

## 2. Statements to make sure of first

| Statement | Where |
|---|---|
| The state machine has no transition from `primary` to `secondary` | `main/registrar.py`, `StateMachineModel.transitions` |
| `_registrar_handler()` ignores `found` in the states `primary` and `secondary` | `main/registrar.py` |
| `on_enter_primary()` sets the will `(primary absent)`, retained | `main/registrar.py` |
| `set_last_will_and_testament()` disconnects, and connects again | `main/message/mqtt.py` |
| `ServicesCache._connection_state_handler()` ignores a second `found`, because `_begin_registration` is true | `main/share.py` |
| `on_registrar()` registers each Service with each Registrar that is announced | `main/process.py` |

## 3. Tasks

Paths are relative to `src/aiko_services/`.

| Task | Files | Tests, and what each asserts |
|---|---|---|
| T4.1 `ServicesCache` | `main/share.py` | `tests/unit/test_share.py`. `test_a_new_primary_with_no_absent`: the handlers of the old topics are removed, the new ones are added, and the Services come from the new one. `test_the_same_primary_again_changes_nothing`. `test_a_late_reply_of_the_old_primary_is_ignored` |
| T4.2 Demotion | `main/registrar.py` | `tests/unit/test_registrar.py`, with the `election` fixture. `test_a_primary_that_hears_another_becomes_a_secondary`. `test_its_own_announcement_changes_nothing`. `test_two_announcements_in_one_second`: the last one decides. `test_the_will_is_the_usual_one_after_a_demotion`. `test_a_demoted_registrar_can_be_the_primary_again`. `test_a_demoted_registrar_records_no_removal`: its directory is empty |
| T4.3 Integration | `tests/integration/test_registrar_demotion.py`, new | `test_one_primary_after_the_primary_stops`: one primary and two secondaries, 20 rounds. `test_the_demoted_registrar_stops`: the primary stays. `test_each_service_follows_the_primary`: three Services, and each one knows the others. `test_the_mqtt_server_restarts` |

## 4. Proof

```bash
PYTHONPATH=src python -m pytest src/aiko_services/tests/unit/test_registrar.py src/aiko_services/tests/unit/test_share.py -q
```

```bash
PYTHONPATH=src python -m pytest src/aiko_services/tests/integration/test_registrar_demotion.py src/aiko_services/tests/integration/test_registrar_election.py -q
```

Expected: all pass, and none is skipped. The report has the number of
primaries 7 s after each of the 20 stops: 1 each time. Before the change it was
2, in each of 3 rounds. Run the new test on the old source first, and show that
it fails.

## 5. Traps

- The defect depends on time. One round that passes is not a proof.
- The add handler of `do_discovery()` can run two times at a promotion. The
  remove handler does not run when the primary stops.
- A Service that registers again gets a new `time_add`.
- `remove_timer_handler()` decreases the count of handlers even when it removes
  nothing.
- The project lead's Registrar operates on the same computer. Use the helper of
  T1.6 if E1 is merged. If not, use a private MQTT server as
  `test_mqtt_reconnect.py` does.

## 6. Not in this Epic

- A change to the cause: two secondaries can still promote themselves
  (section 9, item 3, of the plan)
- History, the Recorder and `registrar:3` (E5)

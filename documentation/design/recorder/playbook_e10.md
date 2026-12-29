# Playbook E10: proof, operation and documentation

**Status:** Waits for the project lead's approval. **Model:** Opus 5.6.
**Review:** Opus 5.6, in a new session. **Needs:** E0 to E9. Read
[the common steps](playbook_common.md) first.

**Result.** Each goal, G1 to G8, has a proof. The ProcessManager operates the
MQTT server, the Registrar and the Recorder. The documents agree with the
source.

## 1. Statements to make sure of first

| Statement | Where |
|---|---|
| The `run` sub-command calls `aiko.process.run()` with no option | `main/process_manager.py` |
| `aiko.process.run()` accepts `mqtt_connection_required=False` | `main/process.py` |
| `aiko_supervisor.json` has two entries, the Registrar and WhisPlay | `main/daemon_supervisor/aiko_supervisor.json` |
| `respawn.sh` is in `scripts/`, and not in the installed package | `scripts/respawn.sh` |
| `system_start.sh` and `system_stop.sh` do not change (D10) | `scripts/` |

## 2. Tasks

Paths are relative to `src/aiko_services/`.

| Task | Files | Tests, and what each asserts |
|---|---|---|
| T10.1 System test | `tests/integration/test_recorder_system.py`, new | One test for each goal, `test_g1_...` to `test_g8_...`. Each one asserts the text of "Accepted when" in section 1 of the plan. G8 also needs a person |
| T10.2 Fault tests | `tests/integration/test_recorder_faults.py`, new | `test_a_full_file_system`: a real small one. `test_a_damaged_store`. `test_two_recorders`. `test_the_mqtt_server_restarts`: each Service connects again, and the time that this takes. `test_a_high_log_rate` |
| T10.3 ProcessManager | `main/process_manager.py`, `main/daemon_supervisor/aiko_supervisor.json` | `tests/unit/test_daemon_supervisor.py`: `test_the_order_of_the_definition`. `tests/integration/test_process_manager_system.py`, new: `test_start_with_no_mqtt_server`, `test_kill_each_process`, `test_no_process_stays_after_the_stop` |
| T10.4 Operation documents | `main/daemon_supervisor/ReadMe.md`, `documentation/tutorials/production_instance.md` | A person follows the steps on a host that has `mosquitto` as a service |
| T10.5 Concept documents | `concepts/recorder.md`, `concepts/registrar.md`, `concepts/dashboard.md`, `concepts/share.md`, the release notes | The lint and the document checks. A search for each old name, for example `forget`, `hard-coded` and `monotonic` |
| T10.6 Conclusions | `documentation/design/recorder/recorder_mvp_plan.md`. Proposals for `g_03` and `e_06`, in a separate pull request | A table: each lesson of E0 to E9, and its result |

T10.5 also corrects what `recorder.md` says about `recorder:0`: the capacity
(128 in one place, 2 in another), the braces in place of parentheses, the names
`record` and `record_start`, and "No remote method API yet".

## 3. Proof

```bash
PYTHONPATH=src python -m pytest src/aiko_services/tests/integration/test_recorder_system.py src/aiko_services/tests/integration/test_recorder_faults.py src/aiko_services/tests/integration/test_process_manager_system.py -q
```

Expected: all pass, and none is skipped. The report has one line for each goal,
with the test and its result. A goal with no proof is reported as not proved.

## 4. Traps

- Two MQTT servers cannot use one port. On a host with `mosquitto` as a
  service, a person stops and disables that service first. No test does this.
- A ProcessManager that cannot connect at start exits, and leaves its
  processes. The option of T10.3 corrects that.
- Seven seconds after a restart of the MQTT server, one test showed no
  Services. The cause is not known. Do not only make the wait longer: find how
  long it takes, and if all Services connect again.
- A small file system needs a disk image. On macOS and on Linux the commands
  are different, and Linux can need more permissions. If so, skip the test
  there, and say so.
- The definition needs the path of a checkout for `respawn.sh`.

## 5. Not in this Epic

- Improvements of the ProcessManager (D17)
- E11 and E12

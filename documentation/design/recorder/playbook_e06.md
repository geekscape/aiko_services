# Playbook E6: change stored records

**Status:** Waits for the project lead's approval. **Model:** Opus 5.6.
**Review:** Opus 5.6, in a new session. **Needs:** E5. Read
[the common steps](playbook_common.md) first.

**Result.** `aiko_recorder add`, `update` and `redact` operate, through the
Recorder and with `-b`. A redacted text is gone from the files of the store.
Section 5 of the [record form](record_form.md) is the contract. Opus stops
after each task.

## 1. Statements to make sure of first

| Statement | Where |
|---|---|
| `RecordStore.read()`, which was `list()` before E3, already applies `update` and `redact` lines (T2.8) | `main/record_store.py` |
| The next number is larger than each number in `changes` (T2.4) | `main/record_store.py` |
| `main/recorder_cli.py` has `-b`, and no sub-command uses the store without it (T3.9) | `main/recorder_cli.py` |
| The Recorder holds the lock on its store (T3.3) | `main/recorder.py` |

## 2. Tasks

Paths are relative to `src/aiko_services/`. Unit tests are in `tests/unit/`.

**T6.1** `update` and `redact`. Files: `main/record_store.py`,
`main/recorder.py`. Tests in `test_record_store_change.py`, new:

| Test | Asserts |
|---|---|
| `test_the_same_as_a_simple_model` | 200 stores with random changes and many starts show the same records as a dictionary |
| `test_a_redact_is_final` | An `update` after it has no effect |
| `test_each_copy_of_a_change_is_damaged` | With one of the two copies damaged, the result is correct |
| `test_the_text_is_not_in_the_files` | A search of each byte of the store finds none of it, also for a record with updates |
| `test_text_that_is_not_ascii` | The line keeps its size, and `parse()` reads it |
| `test_a_record_in_two_files` | After a write error, the text is gone from the complete line and from the part of a line |
| `test_which_records_can_change` | Each row of section 5.4. The new text of a refused `update` is not in the files |
| `test_4096_numbers_in_one_request` | At most six flushes |
| `test_a_history_record` | The key stays, and the value is gone |
| `test_a_power_failure_in_a_redact` | 1,000 rounds with fixed seeds, and more stops during the recovery. No text is shown or left, and no other record changes |
| `test_a_place_that_moved` | `changes` is made again, and then the start. No other line is damaged |
| `test_a_redacted_key_is_stored_again` | The record stays redacted |
| `test_a_change_with_no_reply` | The command says that the result is not known, and ends with status 1. The same command again gives the same result |
| `test_a_change_with_no_permission` | FunctionGate denies `update` and `redact`: one warning, no reply, and no byte of the store changes |
| `test_the_ring_buffer_changes_too` | `lru_cache.TOPIC` does not show the text |

**T6.2** Commands. Files: `main/recorder_cli.py`, `concepts/recorder.md`. Tests
in `test_recorder_cli.py`:

| Test | Asserts |
|---|---|
| `test_add_update_redact_with_a_recorder` | Each one changes the store, and shows what it did |
| `test_the_same_with_b` | The same result, with no Recorder and no MQTT server |
| `test_b_while_a_recorder_holds_the_lock` | An error, and no change |
| `test_redact_shows_the_records_and_asks` | With no answer or `n`, no change. `--yes` does not ask |
| `test_redact_says_what_it_cannot_do` | The text names backups, copies that were sent, old blocks, and the key and source that stay |
| `test_a_write_to_allow_change_has_no_effect` | A client cannot set it, and the Recorder publishes the value in force |
| `test_a_change_that_is_not_allowed` | The command reads `allow_change`, sends no request, names `--allow_change` in its error, and ends with status 1 |

## 3. Proof

```bash
PYTHONPATH=src python -m pytest src/aiko_services/tests/unit/test_record_store_change.py src/aiko_services/tests/unit/test_recorder_cli.py -q
```

Expected: all pass. Then, in a temporary store, redact a record and search the
files for its text:

```bash
grep -r "TEXT_OF_THE_RECORD" STORE
```

Expected: nothing found, and status 1. `aiko_recorder doctor` ends with
status 0.

## 4. Traps

- Take out each condition of section 5.2 of the record form, one at a time, and
  see a test fail. A count of damaged lines in `changes` shows it. The view of
  the records does not, because the copy in the sequence hides it.
- The checksum of a line can be incorrect during the recovery. Do not use it as
  a condition for a write.
- A power failure can leave a part of two command words.
- An open file with `O_APPEND` always writes at its end. Use a different file
  descriptor to write over.
- This is the only code that changes bytes of a closed file. Keep it in one
  function.

## 5. Not in this Epic

- Roll-ups, and the removal of files to make space (after the MVP)
- An `erase` command (D27)

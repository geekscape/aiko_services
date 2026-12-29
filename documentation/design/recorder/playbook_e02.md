# Playbook E2: a safe store for records

**Status:** Waits for the project lead's approval. **Model:** Opus 5.6.
**Review:** Fable 5.2, for the record form and the file layout. **Needs:** E0.
Read [the common steps](playbook_common.md) first.

**Result.** A module that keeps records in files, with no MQTT server and no
Recorder. It obeys the eight rules of section 4.15 of the plan. The forms are
in [record form](record_form.md), which is the contract. Opus stops after each
task.

## 1. Statements to make sure of first

| Statement | Where |
|---|---|
| `parse()` copies the rest of the payload at each value (`payload[i:]`) | `main/utilities/parser.py` |
| `generate_symbol("'q'")` gives no length, and `parse()` then gives `q` | `main/utilities/parser.py` |
| `Storage.add(name)` makes an empty file, and a symbolic link `name` to it. If the name exists, it only prints an error | `main/storage/storage_file.py` |
| `Storage` paths depend on the current directory | `main/storage/storage_file.py` |
| `create_storage()` accepts `register_service=False`, and HyperSpace uses it | `main/storage/storage_file.py`, `main/hyperspace.py` |

## 2. Tasks

Paths are relative to `src/aiko_services/`. Unit tests are in `tests/unit/`.
The new module is `main/record_store.py`, with the Interface `RecordStore` and
the Implementation `RecordStoreFileImpl`. Its seven functions are `add`,
`list`, `update`, `redact`, `flush`, `close` and `check`. In this Epic,
`update` and `redact` raise `NotImplementedError`.

| Task | Files | Tests, and what each asserts |
|---|---|---|
| T2.1 Parser. A commit of its own | `main/utilities/parser.py`. A copy of the old one in `tests/unit/parser_reference.py` | `test_parser.py`. `test_the_same_result_as_before`: 1 million random payloads give the same value, or the same type of error. `test_text_that_starts_with_a_quote`: `'q'`, `"q"`, `'` and `"` go through `generate()` and `parse()` with no change. `test_a_large_message_is_not_slow`: the time for 64 KB is less than 40 times the time for 4 KB |
| T2.2 Interface and record form | `main/record_store.py` | `test_record_form.py`, new: each example of the record form is written and read exactly, and difficult text is the same after a write and a read. This includes a carriage return, U+2028, and a backslash before `n`. `test_record_store.py`, new, the contract tests, with the Implementation as a parameter: `test_records_are_in_order_of_arrival`, `test_list_with_sources_count_and_position`, `test_storage_and_hyperspace_are_not_changed` |
| T2.3 Four properties | `main/record_store.py` | `test_record_store.py`. `test_a_payload_of_bytes`. `test_list_after_a_position`. `test_a_position_is_never_used_again`: also after a start. `test_flush_before_the_reply`: a `flush()` returns only after each record is on disk |
| T2.4 Rules 1 to 5 | `main/record_store.py` | `test_record_store.py`. `test_a_file_closes_at_its_maximum`. `test_the_clock_goes_back`. `test_start_after_damage_uses_the_next_file`. `test_after_a_flush_error_the_file_changes`: the same numbers are in the next file, and a reader gives each record one time. `test_no_number_is_used_again`: random normal stops, kills, cuts and a lost newest file. `test_a_new_store_has_no_abrupt_mark` |
| T2.5 Rules 6 to 8 | `main/record_store.py` | `test_record_store.py`. `test_a_read_continues_after_damage`, with the number of absent records. `test_a_removed_index_is_made_again`, and the same for the summary and `changes`. `test_an_index_that_omits_a_record_is_not_used`. `test_the_index_gives_the_same_as_a_complete_read`, also with absent records and marks. `test_a_change_that_is_only_in_changes_stays`. `test_the_start_adds_a_change_that_changes_does_not_have`. `test_an_abrupt_stop_has_a_mark`. `test_check_changes_nothing`: compare each byte and each file time |
| T2.6 Names from the bus | `main/record_store.py` | `test_record_store.py`. `test_no_name_makes_a_file`: `..`, `/etc/x`, an empty name, a control character, 257 characters, `A` and `a`, and a colon at the end. The list of files is the same before and after |
| T2.7 Damage | `tests/unit/test_record_store_damage.py`, new | `test_the_last_write_is_cut_at_each_byte`, `test_a_power_failure`, `test_one_byte_changes`, `test_a_block_becomes_zero`, `test_each_file_is_removed`, `test_an_error_in_each_write_flush_and_rename`. Each one asserts the three promises of section 4.15. Fixed seeds |
| T2.8 Lines of E6 | `main/record_store.py` | `test_record_store.py`. `test_an_update_line_is_applied`, `test_a_redact_line_hides_the_record`, `test_a_redact_is_final`, `test_an_unknown_word_is_ignored_and_counted`. The test writes the lines |

## 3. Proof

```bash
PYTHONPATH=src python -m pytest src/aiko_services/tests/unit/test_parser.py src/aiko_services/tests/unit/test_record_form.py src/aiko_services/tests/unit/test_record_store.py src/aiko_services/tests/unit/test_record_store_damage.py -q
```

Expected: all pass, in less than 60 s. `git diff --stat` shows no change in
`main/storage/` or `main/hyperspace.py`.

For each rule 1 to 8, the report says which test failed when the rule was taken
out, and how often the damage occurred.

## 4. Traps

- To replace a file of a `Storage` entry, rename to its real path. A rename to
  the entry replaces the link.
- `LENGTH` counts characters, and offsets count bytes. Do not use
  `splitlines()` or a file in text mode.
- The top-level `.root` is an absolute link, by design. A copy of a store leads
  to the original until a person changes that link. Test that it is refused
  before the change, and that it operates after it.
- On macOS, `fsync` does not empty the memory of the disk. Use `F_FULLFSYNC`.
- Flush the new file, its link and the seven directories before the first
  record.
- A test can pass because the damage did not occur. Count it.
- Two Actors with the same name cannot be in one process. `Storage` is an
  Actor, so each test uses a different name.
- Do not correct the colon keyword of `parse()` (section 9, item 16, of the
  plan).
- After T2.1 is merged, tell the session "CC10: Aiko REPL" (D25).

## 5. Not in this Epic

- The Recorder, the bus and the lock on the store (E3)
- The write of `update` and `redact` lines (E6)
- SQLite and memory (E12), and a change to `Storage` (D26)

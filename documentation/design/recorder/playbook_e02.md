# Playbook E2: a safe store for records

**Status:** Approved 2026-12-30. T2.1 to T2.8 are done. **Model:** Opus 5.6.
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

**Report, 2026-12-30.** Each rule was taken out of the Implementation, one at a
time, and the record tests were run. The names below are without `test_`.

| Rule taken out | Tests that failed | One of them |
|---|---|---|
| 1. Checksum, number | 8, 7 | `one_byte_changes`, `each_file_is_removed` |
| 2. Only add | 8 | `the_last_write_is_cut_at_each_byte` |
| 3. Flush of the file, of its name | 9, 3 | `a_power_failure` in both |
| 4. Next file after damage | 5 | `start_after_damage_uses_the_next_file` |
| 5. Next file after an error | 11 | `an_error_in_each_write_flush_and_rename` |
| 6. A read continues | 5 | `a_read_continues_after_damage` |
| 7. Examine the index, and each record from it | 1, 2 | `an_index_that_omits_a_record_is_not_used`, `an_index_with_a_wrong_place_is_not_used` |
| 8. Mark, jump of the numbers | 11, 12 | `no_number_is_used_again` in both |

How often the damage occurred in one run:

| Test | Damage |
|---|---|
| Last write cut at each byte | 253 cuts, 249 incomplete lines |
| Power failure | 80 stores. 275 files with a different end, 115 names lost or old |
| One byte changed | 275, and at most 2 records lost for each |
| A block becomes zero | 160, and at most 6 records lost for each |
| Each file removed | 26 |
| Errors | 100 in a write, 100 in a flush, 63 in the flush of a name, 22 in a rename |

The random power failure test also passed with 32 other seeds, 150 stores each.

**Review, 2026-12-30.** Fable 5.2 found no difference between the bytes and the
contract in 143,027 random lines. It found these defects, which are corrected
and have tests:

- A `changes` file that lost complete lines was used as it was.
- The only file of a kind became empty, and its numbers started again at 0.
- After a normal stop, File continued in a file with a damaged line.
- A line that is not a list, with a correct checksum, stopped the start.

Four items change the contract, and wait for the project lead:

1. *Position.* If the file of a position is lost, `list` after that position
   cannot show how many records are absent. A position with the number,
   `(FILE, OFFSET, NUMBER)`, corrects this. No line on the disk changes. It
   must be decided before E3, because callers store positions.
2. *`abrupt` mark.* It does not have the size of the jump, so 200,000 and the
   maximum of 8 MB can never change. `(mark NUMBER AT abrupt PREVIOUS)` has it.
   It must be decided before the first store in use.
3. *`update` of a `binary` record.* The contract does not say if its `DATA` is
   text or base64. It must be decided before E6.
4. *`redact` of many numbers.* Section 5.1, "Order of the steps", has one mark
   for one request, and the mark has one `TARGET`. It must be decided before E6.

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

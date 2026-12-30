# Recorder: record form on disk

**Status:** Specification, version 1, from Epic E0 (T0.4), 2026-12-29.
`src/aiko_services/main/record_store.py` implements it, from Epic E2. The lock
is from Epic E3. The write of `update` and `redact` lines is from Epic E6.

**Summary.** The Recorder keeps its records in files of text. Each line is one
S-expression, with a number and a checksum. This document specifies each type
of line, each file, and the shared variables that show the state of the store.
Each form has an example that a test can use. The examples are exact: a script
made them, and each checksum is correct. The design and its reasons are in the
[plan](recorder_mvp_plan.md), section 4.2, "Store", section 4.12, "Update,
redact and roll-ups", and section 4.15, "Damage and abrupt stops". The messages
on the bus are in [recorder.md](../../concepts/recorder.md).

## 1. Lines

### 1.1 Rules for each line

```
(WORD VALUE ... CHECKSUM)
```

1. A line is UTF-8 text and ends with one new line character. No other new line
   character is in it.
2. One space is between two values. Section 5.3 has the one exception.
3. The first value is the command word. A reader ignores a word that it does
   not know, and counts the line. It does the same for a type of mark that it
   does not know. A known word with one more value is a damaged line, so new
   data needs a new word or a new type of mark. In an index or a summary, a
   line that is not known makes File write that file again.
4. The checksum is the CRC-32 of all bytes before it, which includes the space
   before it. It has eight hexadecimal digits, in lower case.
5. A reader opens a file as bytes, and divides it only at the byte `0a`. A
   record can hold other characters that Python reads as the end of a line, for
   example a carriage return.
6. `parse()` reads each correct line. A reader can use a regular expression for
   the usual form, if it gives the same result.

### 1.2 Values

| Value | Form |
|---|---|
| `NUMBER`, `TARGET`, `COUNT`, `OFFSET`, `SIZE` | Decimal digits, with no sign and no zeros before the number |
| `AT` | Arrival time in UTC, always 32 characters: `2026-12-29T03:15:07.123456+00:00` |
| `SOURCE`, `KEY` | A symbol, as `generate()` writes it after T2.1. It has a length only if it needs one |
| `DATA` | `LENGTH:TEXT`, always with the length. Empty text is `""` |

- *Escape.* In `DATA`, a backslash is `\\` and a new line is `\n`. No other
  character changes. `LENGTH` is the number of characters, not bytes, after
  the escape. A reader decodes from left to right, one time. Two replacements,
  one after the other, give a wrong text for line 27 of the examples.
- *Time.* `datetime_now_utc_iso()` omits the microseconds when they are zero.
  The writer thus uses `isoformat(timespec="microseconds")`. A reader accepts
  both forms.
- *Limits.* `SOURCE` and `KEY` have 1 to 256 characters. They have no control
  character and do not end with a colon. `parse()` reads a first value that
  ends with a colon as a keyword, and these values are first in a list in some
  messages.

### 1.3 Types of line

| Line | Use | Files |
|---|---|---|
| `(record NUMBER AT SOURCE DATA CHECKSUM)` | A `log` record that is text | `log/N` |
| `(binary NUMBER AT SOURCE DATA CHECKSUM)` | A payload that is bytes. `DATA` is base64 | `log/N` |
| `(history NUMBER AT SOURCE KEY DATA CHECKSUM)` | A `history` record | `history/N` |
| `(update NUMBER AT TARGET DATA CHECKSUM)` | A new value for the record `TARGET`. `DATA` is always text, also if `TARGET` is a `binary` line | `KIND/N`, `KIND/changes` |
| `(mark NUMBER AT TYPE ... CHECKSUM)` | An event, section 1.4 | `KIND/N`, `KIND/changes` |
| `(redact NUMBER AT SOURCE DATA CHECKSUM)` | A `record` or `binary` line that was written over | `log/N` |
| `(redact  NUMBER AT SOURCE KEY DATA CHECKSUM)` | A `history` line that was written over. It has two spaces after the word | `history/N` |

- *One number for each line.* The numbers start at 0 in each kind and increase
  by one for each line, also for `update` and `mark`. A number is never used
  again. After an abrupt stop, the numbers continue 200,000 higher (section 3,
  "Start"). One file has at most 149,797 lines, because the smallest line has
  56 bytes. Thus a number that was lost, or that a client saw before the flush,
  never goes to a different record.
- *Position.* `(FILE, OFFSET, NUMBER)`: the file number, the offset in bytes
  of the start of the line, and the number of the line. A caller stores it, and
  does not interpret it. If the file is lost, a reader that continues after the
  position uses `NUMBER` to show how many records are absent. After a write
  error, a record can be in two files, and each position is correct.

### 1.4 Marks

| Mark | Meaning |
|---|---|
| `(mark NUMBER AT ended SOURCE CHECKSUM)` | The process of `SOURCE` ended. Records that follow are from a different process |
| `(mark NUMBER AT stop CHECKSUM)` | The Recorder stopped normally |
| `(mark NUMBER AT abrupt PREVIOUS CHECKSUM)` | At this start, `stop` was not the last line. The last records before it can be lost. `PREVIOUS` is the largest number that a line has before this start, or `none` |
| `(mark NUMBER AT redact TARGET (PLACE ...) CHECKSUM)` | `TARGET` is redacted. Each `PLACE` is `(FILE OFFSET SIZE)` |

In a `PLACE`, `FILE` is a file number or `changes`. `SIZE` is in bytes, and
includes the new line character. `stop` and `abrupt` are in each sequence.
Absent records have no mark in a file: a reader finds them from the numbers.
The numbers between `PREVIOUS` and `NUMBER` of an `abrupt` mark are not absent
records. A reader uses these two numbers, and not 200,000. A later version can
thus change the jump and the maximum size of a file.

### 1.5 Examples

```
(record 17 2026-12-29T03:15:07.123456+00:00 aiko/robbie/1201/0/log 65:2026-12-29T03:15:07.120001+00:00     INFO  CAMERA Frame rate 29.9 03741de5)
(record 18 2026-12-29T03:15:07.123456+00:00 aiko/robbie/1201/0/log 29:File "x\\y.py"\nKeyError: 'a' 05512128)
(record 19 2026-12-29T03:15:07.123456+00:00 aiko/robbie/1201/0/log "" 489f14e7)
(record 20 2026-12-29T03:15:07.123456+00:00 aiko/robbie/1201/0/log 7:clé: 42 2d9ee4c9)
(binary 21 2026-12-29T03:15:07.123456+00:00 aiko/robbie/1201/0/log 4:AP9B ef8ba2f2)
(update 22 2026-12-29T03:15:08.123456+00:00 17 8:new text 22472b40)
(mark 23 2026-12-29T03:15:08.123456+00:00 ended aiko/robbie/1201/0/log 601e515c)
(mark 24 2026-12-29T03:15:08.123456+00:00 stop a73a5dd7)
(mark 26 2026-12-29T03:20:41.000000+00:00 redact 17 ((1 4096 146) (1 4931 68) (changes 0 68)) ee928700)
(record 27 2026-12-29T03:15:07.123456+00:00 aiko/robbie/1201/0/log 14:C:\\new\\table 775e6b3a)
(mark 200028 2026-12-29T03:20:41.000000+00:00 abrupt 27 fd72fb2f)
(history 3 2026-12-29T03:15:07.123456+00:00 registrar aiko/robbie/1201/1@2026-12-29T01:00:00.000000+00:00 167:(add aiko/robbie/1201/1 camera github.com/geekscape/aiko_services/protocol/actor:0 mqtt pi (ec=true) 2026-12-29T01:00:00.000000+00:00 2026-12-29T03:15:07.100000+00:00) 3d218f43)
```

- Line 18 is the text `File "x\y.py"`, a new line, and `KeyError: 'a'`.
- Line 20 has seven characters and eight bytes in `DATA`.
- Line 21 is the three bytes `00 ff 41`.
- Line 26 shows only the form. Its places are not places in this list.
- Line 27 is the text `C:\new\table`, with no new line and no tab.

## 2. Files

```
STORE/lock              the lock (flock), and the version of the store
STORE/log/0             closed file of the sequence
STORE/log/0.index       index of the closed file 0
STORE/log/1             active file
STORE/log/summary       one line for each closed file
STORE/log/changes       second copy of each update and redact mark
STORE/history/...       the same names
```

- *Entries of `Storage`.* `log` and `history` are Categories. Each name in them
  is an entry, thus a symbolic link to the real file. To replace a file, write
  a temporary file next to the *real* file, flush it, then rename it to the
  real path. A rename to the entry replaces the link, and `Storage` then holds
  the old file.
- *Real path.* The top-level `.root` of `Storage` is the only absolute link,
  and each entry goes through it. This is the design of `Storage`: after a
  store moves, a person changes that one link to the new location, and all
  entries operate again. Until then, the entries of a moved store lead to
  nothing, and those of a copy lead to the original. Thus the Recorder and
  each command refuse a store if the real path of its `.root` is not the
  store. The error, and `doctor`, show the command that changes the link.
- *Maximum size.* The active file closes when the next line does not fit in
  8,388,608 bytes. A line is never in two files. A line that is larger is not
  stored, and is counted in `metrics.not_stored`.
- *Records that are not stored.* When storage is `stopped`, or too many records
  wait, each record that is not stored uses a number (D42). A reader thus shows
  absent records. At most 16,384 records use a number until the next write, so
  the count that a reader shows can be too small.
- *`binary` lines.* The Recorder gets each payload as bytes. A payload that is
  not UTF-8 text becomes a `binary` line, and each other one a `record` line.
- *Permissions.* Each file is readable and writable only by its owner.
- *Lines of `changes`.* Each one is the same bytes as the line in the sequence,
  with the same number. Both are flushed before the reply.
- *To make `changes` again,* use each correct line of the old file and each
  change in the sequence, in the order of their numbers. A change that is only
  in the old file is not lost. After a flush error in `changes`, make it again.

### 2.1 Lock and version

`lock` has one line. A Recorder that finds a larger version does not start.

```
(store 1 56ee3ed5)
```

### 2.2 Index

The first line describes the file. Then there is one line for each source, and
one line for the lines that have no source.

```
(index FILE SIZE LINES FIRST_NUMBER LAST_NUMBER SOURCES ABSENT CHECKSUM)
(source SOURCE COUNT FIRST_AT LAST_AT (OFFSET ...) CHECKSUM)
(other COUNT (OFFSET ...) CHECKSUM)
```

```
(index 0 1200 8 0 7 2 0 aa521d61)
(source aiko/robbie/1201/0/log 5 2026-12-29T03:15:07.123456+00:00 2026-12-29T03:20:41.000000+00:00 (0 146 292 584 876) 06aea93b)
(source aiko/x/7/0/log 2 2026-12-29T03:15:07.123456+00:00 2026-12-29T03:20:41.000000+00:00 (438 730) a588161a)
(other 1 (1022) 307cfccb)
```

An `ended` mark is in the offsets of its source. `other` has `update` lines and
the marks `stop`, `abrupt` and `redact`. `COUNT` is the number of offsets.
`FIRST_AT` and `LAST_AT` are the smallest and the largest time, also if the
clock went back.

- *Absent records.* `ABSENT` is the number of absent records and damaged lines
  in the file. If it is not 0, a reader reads the complete file, because the
  index cannot show where they are.
- *A correct index.* All these agree: each checksum, `SIZE` with the size of
  the file, `SOURCES` with the number of `source` lines, and `LINES` with the
  sum of each `COUNT`. One more condition applies if `ABSENT` is 0. Each
  number from the first to the last then has a line, or an `abrupt` mark in
  the file goes over it. This finds an index that omits a record and agrees
  with itself. If one of these is wrong, File makes the index again.

### 2.3 Summary

One line for each closed file, in the order of the file numbers. One line for
each start after an abrupt stop, with the numbers of its `abrupt` mark:

```
(file FILE SIZE LINES FIRST_NUMBER LAST_NUMBER FIRST_AT LAST_AT ((SOURCE COUNT FIRST_AT LAST_AT) ...) CHECKSUM)
(start NUMBER AT PREVIOUS CHECKSUM)
```

```
(file 0 8388520 56298 0 56297 2026-12-29T03:15:07.123456+00:00 2026-12-29T03:20:41.000000+00:00 ((aiko/robbie/1201/0/log 56290 2026-12-29T03:15:07.123456+00:00 2026-12-29T03:20:41.000000+00:00) (aiko/x/7/0/log 5 2026-12-29T03:15:07.123456+00:00 2026-12-29T03:20:41.000000+00:00)) 19cfc399)
(start 200028 2026-12-29T03:20:41.000000+00:00 27 cd08afc0)
```

`FIRST_NUMBER` and `LAST_NUMBER` show which file has a record, for `update` and
`redact`. They also show that a complete file is absent. A `start` line keeps
the numbers correct when the newest file is lost after more than one abrupt
stop.

## 3. Start and stop

At each start, File does these steps in this order, for each kind:

1. Take the lock. Examine `.root` and the version of the store.
2. Read the summary, `changes` and the last file. Make each one that is absent
   or damaged again, but not the last file.
3. Add to `changes` each change in the sequence that it does not have. The
   summary shows which closed files can have one: `LINES` is more than the
   lines of their sources and `abrupt` marks.
4. Complete each `redact` mark (section 5).
5. Find the largest number: in the last file, the summary, `changes`, and each
   `TARGET` in `changes`.
6. If the store has no line and no summary, start with the number 0. File
   writes the summary before the first record, so a summary with no line shows
   that lines were lost.
7. If the last line of the sequence is a correct `stop` mark with that number,
   the stop was normal. Continue with the next number, in the same file. If
   that file has a damaged line, continue in the next file.
8. If not, the stop was abrupt. The next number is the largest one plus
   200,001. If the last file has a damaged line, start the next file. Write
   `(start NUMBER AT PREVIOUS)` to the summary and flush it. Then write the `abrupt`
   mark with that number, and flush it. If the process ends between the two, the
   number has a `start` line and no mark. The next start does not use that number
   again, and does not give it as `PREVIOUS`. It was not a record, so it is not
   absent.

*Three conditions from the tests of E2:*

- The first record after a start is flushed at once. If not, a kill after a
  normal start leaves the `stop` mark as the last line. The next start then
  uses a number again that a client saw.
- If the newest files are lost with their names, their file numbers are not
  used again. Each `start` line after the last closed file adds one to the
  next file number, and so does the start itself.
- A category can have no directory, or no `.root` in it, after a power failure
  in the first start. File makes the absent part before it reads. If the file
  `_hyperspace_/tracked_paths` of `Storage` is not UTF-8 text, `Storage` cannot
  add an entry. File renames it to `tracked_paths.damaged`, and `Storage`
  starts a new one.

A normal stop is `(exit)`, Ctrl-C or `SIGTERM`. It writes all records that
wait, then the `stop` mark, and flushes. A command with `-b` that writes does
all the steps of a start and of a stop.

## 4. What a reader gives

1. It gives the records in the order of the sequence, oldest first.
2. It ignores a number that it already gave.
3. For a record with one or more `update` lines, it gives the value of the
   `update` with the largest number. The record keeps its place, source, time
   and key.
4. A record is redacted if its own line is `redact`, or if a `redact` mark in
   the sequence or in `changes` names it. An `update` of it then has no
   effect, whatever its number.
5. A number that is not in the sequence and not in `changes` is an absent
   record, unless an `abrupt` mark goes over it. A damaged line is not a
   record, and its number is thus absent. If the newest file is lost with its
   name, no other file knows its numbers. The next `abrupt` mark goes over them,
   and is the only sign.
6. It never gives data from a line with an incorrect checksum.

## 5. Redact

### 5.1 Order of the steps

1. Find each place that has the text of the record. These are each line with
   its `NUMBER`, and each `update` of it, in the sequence and in `changes`. A
   record can be in two files after a write error, and one of them can be a
   part of a line.
2. Add one `redact` mark for each record to the sequence and to `changes`.
   Flush both.
3. Write over each place. Flush.
4. Reply.

A mark has one `TARGET`. A request with many numbers thus adds many marks. It
does each step for all of them together, with one flush for each step, and not
one flush for each number. If a write or a flush fails, the state is `fault` and
the reply is `(item_count 0)`. File does step 3 again after the fault ends, or
at the next start.

At each start, File does step 3 again for each `redact` mark that it has. A
place that is already correct does not change.

### 5.2 Examine a place before a write

File writes to a place only if all these are true. If not, it does not write,
and it reports the place.

- The place starts at the start of a line. It ends with the only new line
  character in it, or at the end of a file that is not the active one.
- For a line that starts with `(update`, `TARGET` is the redacted record. For
  each other line, `NUMBER` is.

The checksum of the line is not a condition, because a stop in the middle of
step 3 leaves it incorrect. The values before `DATA` are the same bytes before
and after step 3, except the command word. Thus File can always read them. File
does not use the command word of a `record`, `binary` or `history` line,
because a stop can leave a mixture of two words.

When File makes `changes` again from the sequence, it first completes each
redact. The lines in the new file have different places, and an old mark can
name one of them. The conditions above then prevent an incorrect write.

### 5.3 The new bytes

The line keeps its size in bytes, so no index changes.

| Part | New bytes |
|---|---|
| Command word | `(record ` and `(binary ` become `(redact `. `(history ` becomes `(redact  `, with two spaces. `(update ` does not change |
| Values before `DATA`, and `LENGTH:` | No change |
| Text of `DATA` | One `*` for each *character* |
| After the text | One space for each byte that the text had more than its characters |
| Checksum | Of the new bytes |

In a part of a line, each byte after `LENGTH:` becomes `*`, and there is no
checksum.

The two last rules for the text are necessary because `LENGTH` counts
characters. With one `*` for each byte, `parse()` reads the line of a text
that is not ASCII with one value too many.

```
(record 17 2026-12-29T03:15:07.123456+00:00 aiko/x/1201/0/log 27:password=hunter2 for robbie af8e0556)
(redact 17 2026-12-29T03:15:07.123456+00:00 aiko/x/1201/0/log 27:*************************** 04671c1f)

(record 20 2026-12-29T03:15:07.123456+00:00 aiko/robbie/1201/0/log 7:clé: 42 2d9ee4c9)
(redact 20 2026-12-29T03:15:07.123456+00:00 aiko/robbie/1201/0/log 7:*******  453822be)

(update 22 2026-12-29T03:15:08.123456+00:00 17 8:new text 22472b40)
(update 22 2026-12-29T03:15:08.123456+00:00 17 8:******** bd49b1de)

(history 3 2026-12-29T03:15:07.123456+00:00 registrar k@t 9:(add a b) 5138c35b)
(redact  3 2026-12-29T03:15:07.123456+00:00 registrar k@t 9:********* f21175cd)
```

`KEY` and `SOURCE` stay. The key of a redacted record must stay known, and
`aiko_recorder redact` must say so before it asks. A line that is damaged
before its `NUMBER` can keep text that `redact` does not find. `doctor` reports
it.

### 5.4 Which records can change

| Request | Result |
|---|---|
| `update` or `redact` of a mark, an `update` line, or a number that does not exist | Refused for that number, and not counted |
| `update` of a redacted record | Refused, and no line is written. The new text must not go to the disk |
| `redact` of a redacted record | No new mark. Counted |
| Either one for a record that waits in memory | Flush first, and then do it |

## 6. Shared variables

A name has at most two parts, because `ECProducer` permits a depth of two. A
value that is not available is absent. "Parameter" means that a client can
change it. For each other variable, the Service publishes the value in force
after a client writes to it. Numbers arrive as text when a client writes them.

### 6.1 Recorder

| Name | Type | Form or values | Example |
|---|---|---|---|
| `lru_cache_size`, `ring_buffer_size` | Parameter | 1 to 4,096 | `128` |
| `reply_limit` | Parameter | 1 to 65,536 records | `4096` |
| `write_period` | Parameter | 0.1 to 60 seconds | `1.0` |
| `storage_free` | Parameter | 0 to 99 percent | `10` |
| `metrics_period` (E8) | Parameter | 1 to 300 seconds | `10` |
| `storage.state` | State | `none`, `restoring`, `storing`, `stopped`, `fault` | `storing` |
| `storage.url` | State | The store. Absent with `--no_store` | `file:/home/pi/.aiko_services/recorder/aiko/` |
| `storage.damaged` | State | Number of damaged lines that File found | `0` |
| `storage.lost` | State | Number of absent records that File found | `0` |
| `allow_change` | State | `true` with `--allow_change`, if not `false`. From E6 | `false` |
| `registrar` | State | Topic path of the primary that it follows | `aiko/robbie/1100/1` |
| `filters`, `lru_cache.TOPIC` | State | As today. Each `.` in `TOPIC` is `%2E` | |
| `metrics.messages_received`, `metrics.messages_handled`, `metrics.messages_ignored` | Counter | Messages of the process, from its start. `received` is the sum of the other two | `884210` |
| `metrics.pending` | Progress | Records that wait to go to disk | `14` |
| `metrics.records`, `metrics.received_b`, `metrics.stored`, `metrics.stored_b`, `metrics.not_stored`, `metrics.evicted`, `metrics.denied`, `metrics.errors` | Counter | An integer, 0 or more, from the start of the process | `884210` |
| `metrics.topics`, `metrics.store_b`, `metrics.store_free_b`, `metrics.loop_delay_ms` | Gauge | A number | `96` |
| `metrics.write_ms`, `metrics.restore_ms` | Histogram | `(COUNT SUM MAX)`, from the start of the process | `(3600 28800.0 61.2)` |
| `process.cpu_percent`, `process.rss_b`, `process.threads`, `process.open_files` | Gauge | A number. CPU is 0 to 100 | `4.1` |
| `metrics.sampled_utc`, `metrics.started_utc` | Time | UTC, as `AT` | `2026-12-29T03:15:07.123456+00:00` |

`storage.state` has one value at a time:

| Value | When |
|---|---|
| `none` | The Recorder has no store (`--no_store`) |
| `restoring` | From the start until the ring buffers are ready |
| `storing` | Usual operation |
| `stopped` | Free space is less than `storage_free`. It returns to `storing` when there is enough space |
| `fault` | A write or a flush failed. It returns to `storing` after a flush succeeds |

E3 makes the Parameters, except `metrics_period`, and the state.
`metrics.pending`, `metrics.not_stored` and the three counts of messages are
also from E3. E8 makes the other
metrics, and T8.1 adds the mapping to OpenTelemetry.

### 6.2 Registrar (E5)

| Name | Type | Form or values | Example |
|---|---|---|---|
| `removal_time` | Parameter | 1 to 300 seconds | `5` |
| `restore_count` | Parameter | 1 to 65,536, or `*` | `256` |
| `restore_duration` | Parameter | 1 second or more, or `*` | `*` |
| `recorder` | State | Topic path of the Recorder that it uses | `aiko/robbie/1150/1` |
| `history.state` | State | `none`, `restoring`, `restored` | `restored` |
| `history.count` | Progress | Records in memory, 0 to 4,096 | `42` |
| `history.pending` | Progress | Removals that are not stored yet | `0` |
| `history.not_stored` | Progress | Removals that left memory and were not stored | `0` |

## 7. Evidence

A scratch script made and read these forms on 2026-12-29, on the development
Mac. The parser was that of commit `b4fe2f3`.

| Test | Result |
|---|---|
| 180,000 lines of `record`, `history` and `update` with difficult text, 81,519 of them not ASCII. Each one written, read, redacted and read again | All correct, and each kept its size |
| The same redact with one `*` for each byte, as in the first prototype | A text that is not ASCII gives a line with one value too many |
| 10,000 simulated power failures in a redact, with 43,306 copies, `log` and `history` records, and more stops during the recovery | No redacted text shown or left. No other record changed |
| 2,000 redacts, then `changes` made again so that its lines move | No other line damaged. Without the conditions of section 5.2: damage in 1,804 rounds |
| A store that moved. Then its top-level `.root` was changed to the new location | No entry opened before the change. After it, the old entries and a new one were correct |
| 36,000 simulated starts after normal stops, kills, cuts and lost files | No number was used again. With the largest number plus one, it occurred in each of 3,000 rounds |
| 5,000 redacts of a record that is in two files, with a part of a line in the first | No text left. With one line only: text left in 3,213 rounds |

Not tested: a real power failure and an SD card. T3.11 and T3.12 do that on a
Raspberry Pi.

The Implementation of E2, on the development Mac, 2026-12-30. Two closed files
of 8 MB and an active one, with 170,050 records of 100 sources:

| Operation | Time |
|---|---|
| Flush of one record, and of 1,000 records (median) | 4.5 ms, 6.2 ms |
| The longest flush. It closes a file, and writes its index and the summary | 43 ms |
| Start, with 0.6 of a file to read | 274 ms |
| The newest 256 records of a usual source, and of a rare one | 1.1 ms, 9.8 ms |
| The newest 4,096 records of all sources | 19 ms |
| All records | 539 ms |

The Recorder of E3, on the development Mac, 2026-12-30. The test
`test_recorder_abrupt_stop.py` stopped it 200 times with `SIGKILL`, while 2,000
records arrived each second. It confirmed about 78,000 records. None was lost,
wrong or stored two times. The first run found the case of a start that ends
before its mark (section 3).

`tests/performance/recorder_performance.py` made these measurements. The store
had 435,009 records in 8 closed files, from 128 active sources and 20,000 old
ones:

| Measurement | Result |
|---|---|
| Disk use | 154 bytes for each record, and 8.5% more for the indexes |
| Size of the summary | 1.9 MB |
| Flush of 1, 100 and 1,000 records (median) | 5.2 ms, 5.6 ms, 6.5 ms |
| Open the store | 186 ms, 10 MB of memory |
| Restore 128 ring buffers of 256 records | 133 ms, 31 MB of memory with the store |
| Read a source with 8 records, one in each file | 66 ms |
| Real Recorder, 1,000 records each second | 15% of one CPU, 68 MB of memory, longest flush 12 ms |
| Real Recorder, 20,000 records each second for 5 s | None lost, 65% of one CPU, 98 MB of memory, longest flush 74 ms |

A flush that also closes a file is the longest one. At 10 records each second,
that occurs about one time in 90 minutes.

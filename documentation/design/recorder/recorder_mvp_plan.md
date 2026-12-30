# Recorder, Registrar and Dashboard: MVP plan

**Status:** Approved by the project lead on 2026-12-29. Epic E0 is done, and
the project lead reviewed it. Section 10.6, "What E0 corrected", has the
differences between this plan and the specification of E0. Section 10.7, "The
project lead's review of E0", has the decisions of that review. The form on
disk is in [record form](record_form.md), and the playbooks start at the
[common steps](playbook_common.md). Epics E1 and E2 are done. Epic E3 is done,
but for its tests on a Raspberry Pi. No other Epic starts without approval.

**Summary.** In this MVP, the Recorder keeps two kinds of record on disk:
log records, and the history of Services that are gone. Later it can keep
more kinds (section 4.5, "Record kinds after the MVP"), and the design
leaves room for them. A Registrar that starts gets its earlier history from
the Recorder. A Dashboard that starts gets the earlier log records of the
Services that a person selects. The MVP is eleven Epics, E0 to E10, done in the
order of their numbers, with a review after each one. After the MVP come E11,
which gives each Service its own log, and E12, which adds SQLite and memory
Implementations of `Storage`. Section 5, "Epics and tasks", has a table of
all the Epics. Section 7, "Open questions", has no question now. Section 11,
"Execution guide", is for the model that does an Epic.

## 1. Goals and acceptance

| Goal | Accepted when |
|---|---|
| G1. Recorder persists and restores | The Recorder process is killed and started again. Each log record that it committed is still available. The Registrar discovers the new Recorder process, with no restart of the Registrar |
| G2. Registrar history is restored | Services stop, then the Registrar is killed and a new one starts. `aiko_registrar list --history` shows the Services that stopped before, with the correct UTC times |
| G3. Removals reach the Recorder | A Service that stops, or is killed, is in the store within `removal_time` after the Registrar removes it. `removal_time` is a Parameter: 5 s by default, and a person can change it at any time. The same is true after the Recorder was down, if the Registrar still holds the removal |
| G4. Dashboard shows earlier logs | A Dashboard that starts after the log records were sent shows them for one Service or many, in one order, then continues with live records. No record is shown twice, except as in section 4.7, "A log for each Service". The Dashboard discovers the Recorder, and discovers it again after the Recorder is killed and started again |
| G5. Each part works alone | With no Recorder, the Registrar and the Dashboard operate as they do today, and the Log page says that no Recorder is available |
| G6. The Recorder shows its performance and resource usage | While the Recorder operates, a person sees its rates, delays, losses, disk, CPU and memory on the Dashboard. A test load makes each value change as expected |
| G7. Shared variables show operation | On the Dashboard, a person sees the important Parameters, state, progress, limits and metrics of the Recorder and the Registrar. A change to a Parameter there applies with no restart. A write to a variable that is not a Parameter has no effect |
| G8. The Recorder has a Dashboard page of its own | A person selects the Recorder, and in 5 s knows if it stores all records, and if not, why. From the page, the person sees live charts, changes a Parameter, and starts or stops a recording. The page shows if each change was applied. It operates on a terminal of 80 by 24 characters |

**Scope rule.** The MVP does only what G1 to G8 need (project lead,
2026-12-29). A new idea goes to section 9, "Follow-up work, not in this MVP",
and not into an MVP Epic. If a task becomes larger than its goal needs, the
Epic does the small part, and the rest also goes to section 9. A task joins the
MVP only when the project lead approves it.

Not in this MVP:

- E11, a log for each Service (section 4.7)
- E12, SQLite and memory Implementations of `Storage`
- Stored metrics, traces, message replay, a FlightRecorder and the OTelBridge
- Roll-ups, and the erasure of stored bytes (section 4.12)
- Services that die while no Registrar operates (section 9, item 12)
- More than one Recorder in a namespace. A client uses the first one that it
  discovers
- History that a Registrar holds while it is a secondary. A secondary that
  becomes the primary does restore its history (section 4.3, "Registrar
  history")

## 2. Decisions already made (project lead, 2026-12-28 and 2026-12-29)

| # | Decision | Recorded for later |
|---|---|---|
| D1 | The Registrar stamps UTC and serves it only in the `history` reply. Live `add` and `remove` keep their fields | Aiko Services has no Time Source. The decision of 2026-10-29 is possibly to be reversed, so that the Registrar is the source of truth for when a Service is discoverable, and then not |
| D2 | `RecorderImpl` has a reference to a `Storage`, and is not itself a `Storage`. All `Storage` Implementations are pluggable, and problems in `Storage` are corrected there, when a command needs it (D26). The MVP uses `file:` only (2026-12-29). This replaces the first decision, SQLite by default | SQLite and memory Implementations, in E12, after the MVP |
| D3 | A merged log is in order of arrival at the Recorder, on the Recorder's clock | Design UTC log records at the source as soon as possible, and keep the arrival order |
| D4 | A log query matches the exact topic path: one run of a process. A terminated Service is selected from the History pane | Design how a restarted Service is recognized: a different process id, the same persona (deferred amendment DA-2) |
| D5 | Each request has the kind of record as an argument (D34). For the kind `history`, another Service stores and restores its own records. For the kind `log`, the Recorder listens to topics (section 4.1, "Recorder functions") | More kinds of history, each with its own source, and the kinds in section 4.5, "Record kinds after the MVP" |
| D6 | All record kinds have CRUD, where Read is List. Storage is permanent, and in the MVP nothing expires. After the MVP, only the limits of D38 remove records automatically (changed 2026-12-30). Tests can use a store that is not permanent, and a roll-up can always replace old records with a summary (section 4.12, "Update, redact and roll-ups") | The MVP has all four for `log` and `history` (D18). Then summaries for each new kind |
| D7 | One storage mechanism. `Storage` becomes the store of StoreForward, and starts with `StorageFileImpl`. `file:` is the first scheme that operates for both. `otlp://` becomes a Forward scheme (2026-12-29) | After the MVP. E2 starts with File, and includes the four properties in section 4.8, "One store for the Recorder and StoreForward" |
| D8 | An incompatible change to an Interface or protocol, in syntax or semantics, increases its version. `registrar` changes from 2 to 3 (2026-12-29, section 4.9, "Protocol versions") | The rule becomes part of the Constitution |
| D9 | If no Service is marked, the Log page shows the highlighted Service, as today (2026-12-29, section 4.4, "Dashboard log") | |
| D10 | `system_start.sh` and `system_stop.sh` do not change. They are the simplest example of Aiko Services. The ProcessManager, which `systemd` or `launchd` starts, operates the full system, and its definition gets the Recorder (2026-12-29, section 4.11, "Operation with the ProcessManager") | |
| D11 | The defaults in section 6, "Default settings", are accepted. The limit of 10% free space stops storage in the MVP (D18), and starts a roll-up later (2026-12-29) | Review them after the Raspberry Pi measurements, T3.12 and T8.4 |
| D12 | `record_stop` stops recording, and does not erase stored records, because storage is permanent (D6, 2026-12-29) | After the MVP, the limits of D38 apply to these records too |
| D13 | The File defects are corrected in `StorageFileImpl` first. The contract tests then hold the correct behavior for all Implementations (2026-12-29) | After the MVP, in E12 (T12.3) |
| D14 | A module `_LOGGER` stays a logger of the process. There is no context variable to find its Service (2026-12-29) | After E11 is done, examine which records are still on the topic of the process (T11.8) |
| D15 | In the MVP, readers accept the old and the new form of a log record, from its first field (2026-12-29) | After the MVP, log records and the stored form of each `Storage` Implementation get a version (T11.7, T12.2) |
| D16 | For now, the common metrics module is `main/utilities/metrics.py`, and its document is replaced (2026-12-29) | Metrics are early work in progress. A separate Claude Code session, with a series of focused Epics, designs them for all of Aiko Services |
| D17 | In the MVP, `scripts/respawn.sh` starts a failed process again, for the MQTT server, the Registrar and the Recorder (2026-12-29) | A separate Claude Code session, with a series of focused Epics, improves the ProcessManager. `launchd`, `systemd` and similar programs are the models |
| D18 | Roll-ups move to after the MVP. `update` and `redact` of stored records are in the MVP, in E6 (changed 2026-12-29. They were after the MVP before). Low disk space stops storage in the MVP | Section 4.12, "Update, redact and roll-ups". T6.1 |
| D19 | Opus 5.6 does most Epics, and Sonnet 5.6 does E1 and E8. Fable 5.2 reviews E0, the record form and file layout of E2, and the design of E4 before its code. Haiku 5.5 does only checks with an exact result (2026-12-29) | Section 11.2, "Epics, models and source". If Sonnet 5.6 needs many corrections in E1, Opus 5.6 does E8 |
| D20 | File keeps one sequence of files for each kind, and not one file for each source. Each record has its source. This answers Q18 (2026-12-29) | Section 4.2, "Store", has the design, and section 10.5, "Two ways to keep records in files", has the reasons |
| D21 | The sequence of files gets extra work in design, implementation and test, for damage and for an abrupt stop of the process or the system. The Recorder is a vital function, and must be robust, reliable and trustworthy (2026-12-29) | Section 4.15, "Damage and abrupt stops", T2.4, T2.5, T2.7, T3.11 and T10.2 |
| D22 | `aiko_recorder` becomes a command with sub-commands: `run`, `exit`, CRUD, a reader that operates like `tail` and `tail -f` with filters, and `doctor` (2026-12-29) | Section 4.16, "Command line". T3.5, T3.9, T3.10 and T6.2. `update` and `redact` are in the MVP (D18) |
| D23 | Each sub-command that uses records goes to the running Recorder. Only `--bootstrap`, `-b`, uses the store directly, as for `aiko_storage_file`. The command never changes from one to the other by itself (2026-12-29) | Section 4.16, "Command line" |
| D24 | A record on disk is one S-expression on one line, with its number and checksum. It is the form on the bus too. `parse()` and `generate()` become faster, and keep quotes. This answers Q16 (2026-12-29) | Section 4.2, "Store". T0.4, T2.1 and T2.2 |
| D25 | `aiko_repl` is not part of this plan or of the MVP. The Claude Code session "CC10: Aiko REPL" owns and does all of it. The two sessions work together when necessary (2026-12-29. Before, its first step was a task of E2) | Its own plan, `documentation/design/repl/aiko_repl_plan.md`, which that session commits. Section 8 of that plan, "Work with the Recorder session", says what each session gives |
| D26 | `Storage` operates like a file system. It holds entries, and does not know what is in them. Each command, such as `aiko_hyperspace` or `aiko_recorder`, decides that, and commands share a form when it makes sense. The Recorder uses `Storage` as it is today, at version 0, and has seven functions of its own for records. A stored record is redacted, and not removed. This answers Q15 (2026-12-29) | Section 4.2, "Store", and section 4.12. `Storage` gets version 1 only when it is really necessary. The number of functions in P7 is a guide, and not a limit |
| D27 | `redact` also writes over the text in the files, so that the text is gone from them. This answers Q19 (2026-12-29) | Section 4.12, "Update, redact and roll-ups". It is the one exception to rule 2 of section 4.15. T6.1 tests it. A separate `erase` is not necessary |
| D28 | The Epic for the store is divided into three: E2, E3 and E6. All Epics have whole numbers in the order of the work, and the tasks follow them. This answers Q20 (2026-12-29) | Section 5, "Epics and tasks", which has the old and new numbers |
| D29 | A position has the number of its record too: `(FILE, OFFSET, NUMBER)` (2026-12-30) | `list` shows how many records are absent after a position whose file is lost. No line on the disk changes |
| D30 | An `abrupt` mark, and its line in the summary, have the largest number before the start (2026-12-30) | A later version can change the jump of 200,000 and the maximum size of a file, and still read each older store |
| D31 | The new value in an `update` is always text, also for a record of bytes (2026-12-30) | E6. The record then has the flag `updated`, and its payload is text |
| D32 | A `redact` mark has one number. A request with many numbers adds one mark for each (2026-12-30) | E6 |
| D33 | The defect of `tracked_paths` in `Storage`, which HyperSpace also has, is corrected immediately after the MVP (2026-12-30) | Section 9, item 25 |
| D34 | The Recorder has five functions, `store`, `restore`, `list`, `update` and `redact`, and not one function `record` with a sub-command. This agrees with each other Interface, and FunctionGate can allow or deny each one (2026-12-30) | Section 4.1, "Recorder functions". D35 changes two of the names |
| D35 | The five functions are `add`, `read`, `list`, `update` and `redact`. `add` replaces `store`, and `read` replaces `restore`. In Aiko Services, `add` puts an item in a container, and `create` makes the container. There is no `destroy`: `record_stop` ends a recording, and a history does not end (2026-12-30) | Section 4.1, "Recorder functions". E3 makes `read` and `list`, E5 `add`, and E6 `update` and `redact`. `RecordStore.list()` becomes `read()` in E3 |
| D36 | In the MVP, the Recorder and its clients share one sender and one reader of replies. The name of the reply topic is `topic_response` (2026-12-30) | T3.5. The other Services change after the MVP (section 9, item 26) |
| D37 | The files of the Recorder have no directories for date and time. A date hierarchy is for StoreForward (2026-12-30) | Section 4.2, "Store", and section 4.8, "One store for the Recorder and StoreForward" |
| D38 | After the MVP, old records are removed automatically. A maximum size always applies. An expiry period, for example two weeks, applies only if a person sets it. This changes D6, and answers Q21 (2026-12-30) | Section 4.12, "Update, redact and roll-ups", and section 9, item 28 |
| D39 | `aiko_recorder` has no default sub-command: `aiko_recorder run` starts it. This changes "What operates today continues" in section 4.16. `aiko_registrar` does not change: `run` stays optional and the default (2026-12-30) | Section 4.16. No release has `aiko_recorder`. Each release has `aiko_registrar`, so a change there needs a plan (section 9, item 29) |
| D40 | `ECProducer` and `ECConsumer` permit a `.` in a key, as `%2E` in the item name. This is not a third level (2026-12-30) | `ec_item_name()` in `main/share.py`. Section 9, item 19 stays as it is |
| D41 | `Storage` and HyperSpace get a safe posture, which only reads. `--safe` and `--unsafe` select it, as for `aiko_process run`. `--safe` is the default immediately, with no period of deprecation. This is a security correction, and the first work after the MVP (2026-12-30) | Section 9, item 30 |

## 3. What the source does today

The first four rows are defects that this work meets. Three were reproduced
on 2026-12-28 with a script and no MQTT server. The third row comes from
reading the source.

| Finding | Effect on this work |
|---|---|
| `process.py remove_message_handler()` raises `TypeError` for a wildcard topic | `record_stop` fails for each wildcard filter, and the default filter is one |
| `ServicesCache` keeps its history when the Registrar changes, and adds the reply again. One record became two | Restored history would appear twice in the Dashboard |
| `ServicesCache` asks for history one time, when it connects | It asks before the restore is complete, and never sees the restored records |
| `LogUI` adds one handler for each Service, but all Services of a process share the topic `.../0/log`. Two Services gave two handlers | Selection of two Services in one process shows each record twice. E7 subscribes to each topic one time. The shared topic was a short-cut, and E11 replaces it after the MVP (section 4.7, "A log for each Service") |
| Two Services with the same name in one process share one logger, with two handlers. One record was published two times | The store holds it two times until E11 corrects it, after the MVP |
| `s` selects many Services, but the Log page uses only the highlighted one | Multiple selection needs work in the Log page, not only in the query |
| History times are `time.monotonic()` | They cannot be restored. D1 replaces them |
| `recorder.md` contradicts itself on capacity, escaping and function names | E10 corrects it |

SQLite cost, measured on the development Mac: 100,000 log records in 1,000
commits took 0.6 s and 19 MB. A query for the newest 1,000 records of five
topics took 3 ms. A roll-up of 200,000 records took 0.6 s, and the file went
from 33 MB to 2.7 MB. A Raspberry Pi has not been measured. E12 does that for
SQLite, and E3 for File.

## 4. Design

```
 Services ── /log ───────────────────► Recorder ──► Storage (File)
                                          │
 Registrar ── (add history) ──────────────┤             removals, with UTC
 Registrar ◄─ (read history) ─────────────┤             at start
 Dashboard ◄─ (read log) ─────────────────┘             earlier log records
     ▲─────── /log, direct from each Service            live log records
```

### 4.1 Recorder functions

The Recorder gets records in two ways:

- *It listens.* The Recorder subscribes to message topics, and the sender does
  not know. `record_start` and `record_stop` control this, as today. The MVP
  uses it for the kind `log`.
  Only records from log topics go to the store. `record_start` also accepts
  other topics today, for example `.../out`. Those stay in memory only, as
  today, until the kind for messages has a design (section 4.5, "Record kinds
  after the MVP").
- *A Service manages its own history.* The Service sends its records to the
  Recorder, and asks for them when it starts. The MVP uses this for the kind
  `history`, and the Registrar is the first such Service.

Five functions are added to the `Recorder` Interface (D34, D35). Each request
names its response topic (P3). `add`, `read` and `list` are on the FunctionGate
allow list (P12). `update` and `redact` are on it only with `--allow_change`.

```
(add    TOPIC_RESPONSE KIND SOURCE ((KEY VALUE) ...))     Create
(read   TOPIC_RESPONSE KIND (SOURCE ...) COUNT DURATION)  Read
(list   TOPIC_RESPONSE KIND (SOURCE ...))                 List
(update TOPIC_RESPONSE KIND ((NUMBER VALUE) ...))         Update
(redact TOPIC_RESPONSE KIND (NUMBER ...))                 Delete

(add  TOPIC_RESPONSE history registrar ((KEY VALUE) ...))
(read TOPIC_RESPONSE history (registrar)     256 *)
(read TOPIC_RESPONSE log     (LOG_TOPIC ...) 256 *)
```

- *The names (D35).* In Aiko Services, `create` and `destroy` are for a
  container, or for something that operates. Examples are a Category, a process
  and a Stream. `add` and `remove` are for an item in a container. A record is
  an item in a sequence that already exists, so its function is `add`. `list`
  shows which sources exist, and `read` shows their records.
- *No `destroy`.* `record_stop` ends a recording, and its records stay. When a
  process ends, its source gets an end mark. A history does not end, because
  the next process continues it.

- `KIND` is one kind for each request. The MVP has `log` and `history`. For
  a kind that it does not have, the Recorder replies `(item_count 0)` and
  logs a warning. `add` is only for `history`.
- `SOURCE` is a log topic for `log`. For `history` it is the name of one
  history, such as `registrar`. It is not a topic path, because a new process
  must find the history of the process before it. `(*)` means all sources.
- *Names are checked (P12).* `KIND` and `SOURCE` come from the bus. The
  Recorder accepts only the kinds that it has, and refuses a source that is
  empty, is too long or has a control character. A source is data in a record,
  and never a file name (D20).
- *No new naming scheme (P5).* The `SOURCE` of a history is the protocol name
  of the Service that owns it, for example `registrar`. Two Services with the
  same protocol then share one history. That is correct for the Registrar. A
  different history for each Service needs the logical identity of DA-2.
- `KEY` is the identity of a record in its source. To add the same key
  again has no effect, so a Service can safely repeat a request. The Recorder
  does not examine `VALUE`, so a new history needs no change to the Recorder.
- `add` has at most 64 records in one message. The reply is
  `(item_count N)`, the number of records that are now safely stored.
- The reply to `read` is `(item_count N)`, then N messages. Each message has
  many records, oldest first, and N counts the messages. `NUMBER` is the
  number of the record in its sequence, which `update` and `redact` use:

  ```
  (response (SOURCE NUMBER TIME TEXT) ...)            log
  (response (SOURCE NUMBER KEY VALUE) ...)            history
  (response (SOURCE COUNT FIRST_TIME LAST_TIME) ...)  list, for each kind
  ```

  `do_request()` and the Dashboard's `ListRequest` already read this form.
  Both discard a reply that is not complete, so the Log page must keep the
  part that arrived.
- *Text is never the first or the only value of a list.* `parse()` reads a
  first value that ends with a colon as a keyword, although `generate()` gave
  it a length. In a test on 2026-12-29, `(response TEXT)` failed for a record
  that ends with `Store failed:`. With `SOURCE` and `TIME` before the text,
  25,600 records with difficult text were all correct.
- *One response topic for each request (P3).* A client makes a new response
  topic for each request, and removes its handler when the reply is complete
  or the deadline passes. If not, the reply to a first request and the reply
  to its retry mix on one topic. Each request has a deadline: `do_request()`
  waits with no limit unless the caller gives `timeout`.
- *Size of a reply (P9).* A message has at most 64 records and about 64 KB, and
  has at least one record. This is necessary, and not only faster. The MQTT
  server keeps about 1,000 messages for a slow receiver, and then drops the
  others with no error to the client. In a test, a receiver that stopped for
  1 s got 3,868 of 4,096 messages. With 16 or 64 records in each message, it
  got all 4,096 records.
- `COUNT` and `DURATION` (seconds) are both limits, and `*` means no limit
  from that one. If both are given, the smaller result applies. The client
  sends its own values, and they are Parameters of that client, which a person
  can change at any time:

  | Client | `COUNT` | `DURATION` | Changed by |
  |---|---|---|---|
  | Registrar | `restore_count` | `restore_duration` | Command-line option, shared variable |
  | Dashboard | `log_count` | `log_duration` | Command-line option, keys on the Log page |

  Each count is from 1 to 65,536, or `*`. Each duration is 1 second or more,
  or `*`. An incorrect value has no effect, and the value in force is shown.
- `reply_limit` is the maximum number of records in one reply, whatever the
  client asks for. It is a Parameter of the Recorder: a command-line option
  and a shared variable, 4,096 by default, from 1 to 65,536. A person can
  change it at any time. The change applies from the next reply. An incorrect
  value has no effect, and the Recorder publishes the value in force.
- `DURATION` uses only the Recorder's arrival clock. No clock is compared
  across hosts (P4).

### 4.2 Store

- `RecorderImpl` has a reference to a `Storage`, as `HyperSpaceImpl` does. The
  two Interfaces are never in one class, so their function names are
  independent.
- *Calls are direct.* The Recorder calls its `Storage` object in the same
  process, on the event-loop thread, as HyperSpace does. `list` fills the list
  that the caller gives in `entry_records`. No call goes through the MQTT
  server, and the store is never a registered Service.
- *Two levels (D26).* `Storage` holds entries, as a file system does. The
  Recorder decides what is in its entries:

  | Level | Functions | Who uses it |
  |---|---|---|
  | `Storage`, version 0, no change | The 10 functions of today. The Recorder uses `initialize`, `create`, `add`, `list` and `destroy` | Each command |
  | Records, a small Interface of the Recorder | `add`, `read`, `update`, `redact`, `flush`, `close` and `check`. `read` is `list` until E3 (D35) | The Recorder, and later StoreForward |

- `Storage` makes the Category `log` and the entry `log/0`, a symbolic link to
  a file. The Recorder then opens `log/0` and writes records in it. `list` of
  `Storage` gives the names of entries. `read` of the Recorder's own functions
  gives records.
- *A directory of its own.* The Recorder has its store in a directory that
  HyperSpace does not use. In a test with one directory for both, the list
  that HyperSpace loads had `log` in it. After a `destroy` of `log`, no
  record was there.
- *Current directory.* The paths of `Storage` depend on it. `aiko_recorder run`
  is one process, so it changes to the directory of its store at start. It
  first makes each other path from the command line absolute.
- All `Storage` Implementations are pluggable, and `--store STORAGE_URL`
  selects one. The MVP has `file:` only, because the Recorder opens each entry
  as a file. For the other two, `Storage` first needs functions to read and
  write an entry, and that can be its version 1:

  | `STORAGE_URL` | Implementation | Module | When |
  |---|---|---|---|
  | `file:` | `StorageFileImpl` | `storage_file.py` | MVP, and the default. Permanent. A person can read it with usual tools |
  | `sqlite:` | `StorageSQLiteImpl` | `storage_sqlite.py`, new | E12. Permanent |
  | `memory:` | `StorageMemoryImpl` | `storage_memory.py`, new | E12. Not permanent |

- In the MVP, tests use `file:` in a temporary directory. With `--no_store`,
  the Recorder has no `Storage`, and operates as it does today.
- The Recorder makes its store with `register_service=False`, as HyperSpace
  does, so the store is not a Service of its own.
- *Later: shared memory.* `StorageMemoryImpl` can get an option to share its
  memory with other processes, for example with `mmap` or memcache. It is not
  in the MVP. `memory:` stays private to one process, and `memory:NAME` is
  kept for a shared one. That option needs a design for more than one writer,
  because the MVP permits one process for each store. A memcache server can
  also drop entries when it is full, so it is applicable only to data that can
  be lost.
- *Test with `Storage` of today.* On 2026-12-29, `StorageFileImpl` with no
  change held the files of a Recorder:

  | Test | Result |
  |---|---|
  | Make `log`, add `log/0`, write in it, list it, destroy it | Correct |
  | `add` with 1,000 empty files in `log`. With full files, that is 8 GB | 0.5 ms. `list` 25 ms |
  | `add` of a name that exists | It only prints an error. The content is safe |
  | A stop at each of two steps of `add`, and then `add` again | Correct. One empty file with no name stays |
  | `add` after a change of the current directory | It makes a link that does not operate |

  Thus the Recorder examines each result of `add`, because `Storage` returns no
  error. It also flushes the new file, its link and the seven directories above
  the file, because `Storage` does not. This occurs one time for each 8 MB.
- *Problems that stay in `Storage`.* `add` ignores its second argument, so
  HyperSpace loses the protocol and URLs of a Dependency. The Recorder does not
  need this, so the correction is after the MVP (section 9, item 18).
- In a prototype on the development Mac, 200,000 records used 33 MB in an
  earlier form. With the form of D24, a usual log record has 149 bytes.
  Section 10.5, "Two ways to keep records in files", has the times.
- Storage is permanent. In the MVP, no record goes away because of its age or
  the number of records. After the MVP, the limits of D38 apply (section 4.12).
- Writes are collected, then written and flushed to the disk each
  `write_period`, which is a Parameter: 1 s by default, from 0.1 to 60. If the
  process is killed or the power fails, at most the log records of about one
  period are lost. The records of an `add` request are flushed before its
  reply. Section 4.15, "Damage and abrupt stops", has the design.
- *Low space.* This is the bound that P9 makes necessary. When less than
  `storage_free` of the file system is free, 10% by default, the Recorder stops
  storage and reports it. It removes no stored record, and it continues to
  record in memory. When there is enough space again, storage continues.
- A disk fault does not stop the Recorder. It continues in memory, counts
  what it did not store, and publishes that count. It reports the fault to
  its log at a limited rate, because it records its own log.
- One process for each store. The Recorder holds a lock on a file in the
  store (`flock`), and the operating system releases it when the process
  dies. A second Recorder on the same store refuses to start. The store is
  readable only by its owner, because logs can hold private data.
- *One sequence of files (D20).* A sequence is a set of numbered files, from
  0, that operate as one long file. File adds each record at the end of the
  file with the highest number, the active file. At 8 MB that file closes, and
  the next number starts. `log` and `history` each have their own sequence, so
  many log records do not make the Registrar's history slow:

  ```
  log/0          closed   (SOURCE, times, TEXT) for each record, all sources
  log/0.index             for each source, the offsets of its records in 0
  log/1          active
  log/summary             for each closed file, the sources that it has
  log/changes             a second copy of each update and redact
  history/0      active   (SOURCE, times, KEY, VALUE) for each record
  ```

- *No directories for date and time (D37).* The name of a file is its kind, then
  its number in the sequence of that kind. The number is not the identity of a
  source.
  - A file closes at 8 MB, and not at a time. At 10 records each second, that is
    about 94 minutes. If a file closed for each new directory, a directory for
    each minute would have a file of about 90 KB.
  - The number gives the order, and a clock that changes cannot change it. If
    the numbers started again in each directory, two records could have the
    same position.
  - The summary has the first and last time of each file, so a search by time
    opens only the files that it needs.
- *Order and position.* The order in the sequence is the arrival order of all
  sources, and no clock can change it (D3). A position is the file number,
  the offset, and the number of the record.
- *Index and summary.* They only make a read faster. File makes the index when
  a file closes, then adds one line to the summary. The index of the active
  file is in memory. If an index or the summary is absent or incomplete, File
  makes it again from the records. A test removes each one.
- *Damage.* Each record has a number and a checksum. File finds a damaged or
  absent record, and never returns a wrong one (section 4.15, "Damage and
  abrupt stops").
- *Open files (P9).* File keeps the active file of each kind open, and opens
  one closed file at a time to read it.
- *Record form on disk (D24).* A record is one S-expression on one line. It has
  its number, arrival time, source, payload and checksum:

  ```
  (record 17 2026-12-29T03:15:07.123456+00:00 aiko/x/12/0/log 65:... 169c4884)
  ```

  - *One line.* In the payload, a new line is `\n` and a backslash is `\\`, as
    in JSON. Thus `grep`, `tail` and `wc -l` operate, and a reader finds the
    next record after damage.
  - *The payload always has a length*, so text with quotes, parentheses or a
    colon at its end stays the same.
  - *The checksum* is of all bytes before it. It is the last value.
  - *Other lines.* Bytes are in base64. A change (section 4.12), a mark and a
    `history` record each have a command word of their own. A reader ignores a
    command word that it does not know, and counts it. E0 specifies them all.
  - *Reading.* File reads its usual form with one regular expression, and each
    other form with `parse()`. Both give the same result.

  The alternative was JSON lines. These times are for one record, with its
  checksum, on the development Mac:

  | | S-expression | JSON line |
  |---|---|---|
  | Size | 149 bytes | 178 bytes |
  | Write | 0.9 µs | 1.9 µs |
  | Read | 1.0 µs | 1.6 µs |

  A test wrote and read 571,000 records with difficult text, and each one was
  the same. In 4,000 tests with one changed byte, no wrong record was
  accepted, and at most two were lost. `aiko_recorder read --json` and
  later `aiko_repl parse` give JSON to other programs.
- *Start.* File reads the summary and the active file, which is 8 MB at most.
  The Recorder then restores at most `lru_cache_size` sources, the newest
  first, with `ring_buffer_size` records for each. It reads from the newest
  file back, and stops after 8 files. A source with few records can thus start
  with fewer records in memory. Its stored records stay available to
  `read`.
- *Growth of the summary.* It is in memory, and grows with the store. In a
  test, 4,000 files with 130 sources in each made a summary of 13 MB, which
  loaded in 84 ms. That is about 260 days at 10 records each second. T3.12
  measures it.
- *`read`.* The reply comes from the store, plus the records that wait in
  memory for the next write. It does not come from the ring buffers.
- *Repeated `add` (P9).* For each history, the Recorder keeps the newest
  4,096 keys in memory, and ignores a key that it has. An older key that
  comes again is stored again. The reader merges by key, so it sees the
  record one time.
- An evicted LRU topic loses its shared state only. Its stored records stay.
- *One run of a process (D4).* A topic path has the process id, and a host uses
  a process id again, mostly after it starts again. The Registrar already has
  code for that. Thus one log topic can have the records of two different
  processes. When a process ends, `(absent)` arrives on its `.../0/state`
  topic. In a test, that was true for a normal end, `SIGTERM` and `SIGKILL`.
  The Recorder then stores an end mark in that source, and `read` gives the
  mark at its place. It is lost if the host of the MQTT server loses power.

### 4.3 Registrar history

The Registrar manages its own history. It stores each removal in the Recorder,
and restores its history from the Recorder.

**Discovery of the Registrar.** The Recorder always follows the current
primary Registrar. It uses `do_discovery()`, with a filter for the Registrar
protocol, and starts it once. It accepts the `registrar` history only while
a primary is known, and it shows the primary in its shared variable
`registrar`. Three results of a test on 2026-12-29, with a real MQTT server,
affect the design:

- The add handler also runs for secondary Registrars. The Recorder follows
  only the primary, `aiko.registrar`.
- When a secondary becomes the primary, the add handler can run twice for it.
- The remove handler does not run when the primary stops. The Recorder uses
  the connection state for that.

**Store.** `service_remove()` stamps the UTC time and puts the record in the
Registrar's history, as today. The Registrar then sends `(add ...)`.
The record has both UTC times, so the Recorder does not ask for them. The
live `(remove ...)` message does not change (D1). `time_add` is the time when
this Registrar first knew the Service. After a Registrar starts again, that is
later than the start of the Service. The documents must say so.

**Removal time.** `removal_time` is the longest time, in seconds, from a
removal to its record in the store. The Registrar sends the first removal
immediately. It collects those that follow for at most half of that time, then
sends them together. If no reply comes in the other half, it sends them one
more time. If that also fails, it logs a warning, and keeps them for the next
Recorder that it discovers. `removal_time` is a command-line option and a
shared variable of the Registrar, from 1 to 300. A change applies from the
next removal, with no restart. An incorrect value has no effect, and the
Registrar publishes the value in force.

**Discovery of the Recorder.** The Registrar uses the same `do_discovery()`
API, with a filter for the Recorder protocol. The source of its events is
different: its own Service directory, not a `ServicesCache`. No message goes
to the MQTT server and back.

- `do_discovery()` gets one optional argument, the discovery source. The
  default is the `ServiceDiscovery` of today, so no other caller changes.
- The Registrar supplies a local source with the same `add_handler()` and
  `remove_handler()`. `service_add()` and `service_remove()` call it, after
  they change the directory.
- The handlers get the same six-field list and the same proxy. The proxy
  sends `add` and `read` correctly, because each method and its message
  have the same name.
- Only the primary has Services in its directory, so only the primary asks.
  A secondary that becomes the primary discovers the Recorder when the
  Recorder registers with it.

**Restore.** When the Registrar discovers a Recorder, it sends
`(read ...)` and merges the reply. If no complete reply comes in 5 s, it asks
one more time, then logs a warning. It then asks each 60 s. When a Recorder is killed and started again, the
remove handler cancels a request that waits, and the add handler asks the new
process. With more than one Recorder, the Registrar uses the first one that it
discovered, and logs a warning. If that one goes away, it uses the next one.
The Registrar starts and answers without waiting. After the merge it publishes
a `sync` for history on `/out`, and a `ServicesCache` then asks for history
again. An older client ignores that message.

**Records that wait.** Each history record in the Registrar is marked stored
or not stored. A record is stored when the Recorder replied to its `add`
request, or when it came from a `read`. The records that are not stored are
the value of `history.pending`. The Registrar sends them again in these cases:

- With the next removal
- When it discovers a Recorder
- At least each 60 s, while a Recorder is known

It does not compare its history with the reply, and does not send the stored
records again. The history in memory has a bound of 4,096 records (P9). If a
record that is not stored leaves memory, the Registrar counts it in
`history.not_stored`, and the record is lost.

**Restore limits.** A change to `restore_count` or `restore_duration` makes the
primary Registrar send one new `read` request, so a larger limit gets older
history with no restart. A smaller limit applies from the next request, and
does not remove history that the Registrar has.

**Change of primary.** Only the current primary stores and gets history
through the Recorder. The current primary is the Registrar that the last
`(primary found ...)` message names.

- *Promotion.* A secondary that becomes the primary discovers the Recorder
  and restores its history, as a new Registrar does.
- *Demotion.* A Registrar that is no longer the primary becomes quiet. It
  cancels a request that waits, ignores a late reply, and sends no more
  requests. It keeps the history that it has in memory, and merges it if it
  becomes the primary again.
- *Recorder.* It always follows the current primary, and no other Registrar.

Two defects prevent this today. A test on 2026-12-29 with a real MQTT server
stopped the primary while two secondaries waited:

- Both secondaries became the primary, and both stayed the primary. The state
  machine has no transition from `primary` to `secondary`. `registrar.md`
  records the first part as a known defect.
- The two announcements came with no `(primary absent)` between them. The
  process followed the second Registrar, but its `ServicesCache` continued to
  listen to the first one. This affects each Service that uses discovery.

Epic E4 corrects both:

- A primary that hears a different Registrar announced waits one second, then
  reads the last announcement. If it names a different Registrar, this one
  becomes a secondary. All Registrars get the announcements in the same order
  from one MQTT server, so they all agree on the last one (P4).
- A demoted Registrar also withdraws its MQTT will. If not, its later stop
  publishes `(primary absent)` and removes the correct primary. To change
  the will, the Registrar must connect to the MQTT server again.
- `ServicesCache` compares the announced Registrar with the one that it
  listens to. If they are different, it changes to the new one, with or
  without `(primary absent)`.

*The demotion was tested on 2026-12-29*, with a changed copy of `registrar.py`
and a real MQTT server. Each round had one primary and two secondaries, and
killed the primary:

| Source | Rounds | Primaries after 7 s | Then the demoted Registrar is killed |
|---|---|---|---|
| Today | 3 | 2, in each round | Not applicable |
| With the demotion | 3 | 1, in each round, and the one that is announced | No new announcement, and the primary stays |

The change is one transition, `primary` to `secondary`, one timer of 1 s, and
the usual process will in place of the Registrar's will. The test did not have
Services that follow the primary, history, or a restart of the MQTT server.

**One lost message must not hide all Services.** A client asks for history
first, and then for the Services. If one history message is lost, the client
waits with no limit. In a test on 2026-12-29 with one lost message, the client
knew no Services. The Dashboard has this defect today, and more history makes
it more probable. T5.6 corrects it: the client asks for the Services first,
then for history with a deadline, and it keeps the part that arrived.

**Convergence argument (P4).** In the MVP, a history record never changes after
it is stored. Its identity is its topic path plus the Registrar's `time_add`.
That is its `KEY`. Both sides merge by union, so repeated, late and
out-of-order replies have no effect. The Registrar keeps the newest 4,096 in
memory, and the store keeps all.

**Services that die while no Registrar operates.** These are not in the MVP
(section 9, item 12). The new Registrar never knew such a Service, so it
publishes no removal, and the history does not show it.

### 4.4 Dashboard log

**Discovery of the Recorder.** The Dashboard uses `do_discovery()`, with a
filter for the Recorder protocol. The proxy that it gives sends `read`.

- The Dashboard starts discovery once, when it starts, and not when the Log
  page opens. In a test on 2026-12-29, a handler that was added after the
  `ServicesCache` was ready did not get a Recorder that was already
  registered. It got only the next one.
- The Dashboard makes its `ServicesCache` first, because `do_discovery()`
  can make one that has no history. After it adds the handler, it also looks
  in the directory, in case the cache is already ready.
- Discovery belongs to the Dashboard process, not to a page. A page is made
  again on each resize, which would add one more handler each time.
- When a Recorder is killed and started again, an open Log page asks the new
  process. The model removes the duplicates. Live records continue during
  this time, because they come directly from each Service.
- When the Registrar stops, the remove handler does not run. The Dashboard
  then forgets the Recorder, and discovers it again with the next Registrar.
- With more than one Recorder, the page asks the first one that it
  discovered. If that one goes away, it asks the next one.
- The handlers run on the message thread. They only store the result, and
  the page reads it when it draws.

**Log page.**

- `L` opens the Log page for the marked Services, or for the highlighted one
  if none is marked. The History pane can be highlighted and marked too.
- The page subscribes to the live topics first, then asks the Recorder. When
  the reply arrives, the page puts it before the live records and removes the
  live records that the reply already holds. It compares the topic and the
  complete text, and counts: two equal records in the reply remove at most two
  live ones.
- The Services of one process share a log topic until E11 (section 4.7, "A
  log for each Service"). The page makes one subscription and one request
  for each different topic. With more than one topic, each line shows the
  process. If other Services share the topic, the label says so.
- An end mark shows as a line, `process ended`. For a Service that operates,
  the page shows only the records after the last mark. For a Service from the
  History pane, it shows all of them, because the topic path cannot tell which
  run is correct until DA-2.
- The label shows which Recorder answered, or the reason that none did: no
  Recorder, no reply in 5 s, or only part of a reply (P1: delivery is
  at-most-once).
- Keys on the Log page change `log_count` and `log_duration`: `[` and `]` for
  the count, `{` and `}` for the duration. The page then sends a new request.
  A smaller limit also shows fewer records. The command-line options set the
  first values. The Dashboard is not a Service, so it has no shared variables.
- The merge and the removal of duplicates are in a class with no screen, so
  unit tests cover them. The record type has a `kind` field, so that metrics
  and traces can join the same view later.
- Each page releases its handlers on quit, on resize and on a crash. Today
  that occurs only on `D`.

### 4.5 Record kinds after the MVP

The project lead gave this direction on 2026-12-29. Later, the Recorder can
capture, filter, query, store and retrieve these kinds:

| Kind | Source |
|---|---|
| Logs | In this MVP |
| Metrics | To be designed |
| Traces | To be designed |
| Registrar history | "add", "destroy" and "update", which the Registrar stores. The MVP keeps only Services that are gone |
| Other histories | Each Service that manages its own, with its own source name |
| Messages | Any topic: "in", "out", "control", "state" or "*" |
| Other records | Items that are not messages |

The MVP does two things for this. The store has one record form for all
kinds. A record does not need a topic, because its source is a name.

*Retention for each kind.* `s_03` (REQ-14) gives the history of metrics a bound,
with the oldest values removed first. The limits of D38 are for each kind, and
also remove the oldest records first, so the two agree. The session for metrics
(D16) selects the values for metrics.

These points need a design before the Recorder keeps messages of any type:
private data in the payload, binary payloads, the message rate, and a
Recorder that records its own output.

### 4.6 UTC log records at the source

Today a log record has the local time of its sender, with no zone. The design
uses the functions of `main/utilities/utc_iso8601.py` again. That module is
the later form of the same functions in the project lead's
[task_manager](https://github.com/geekscape/task_manager/blob/main/task_manager.py#L471-L512).

```
today:  2026-12-29_04:35:22.897     INFO  RECORDER text
bus:    2026-12-28T17:35:22.897123+00:00     INFO  RECORDER text
shown:  2026-12-29 04:35:22.897 AEDT     INFO  RECORDER text
```

- *Sender.* `logger.py` gets a log formatter whose time is
  `epoch_to_utc_iso(record.created)`. That is the time of the event, also for
  a record that waits for the MQTT server.
- *Bus and store.* A record is data, so it is UTC. The Recorder stores it
  with no change. It also stores the time in seconds, from
  `utc_iso_since_epoch()`, next to its own arrival time.
- *Display.* `display_time()` changes a value only when all of it is a
  date/time. A new function, `display_log_record(record, utc)`, thus gives it
  only the first field. It keeps the remaining text exactly.
- *Milliseconds.* `display_time()` shows whole seconds. It gets an optional
  argument for milliseconds, because log records need them.
- *Console.* A person reads the console, so it shows local time. Today the
  handler prints the same text that it publishes, so it needs two formats.
- *Other records.* A record from an older sender, or a traceback with no
  time, is shown with no change.
- *Order.* Arrival order stays (D3). The time of the sender is shown, but it
  does not set the order or the `DURATION` limit, because hosts have different
  clocks (P4).

Each record becomes 9 bytes longer. In a prototype on 2026-12-29, the first
record above gave the correct local time in Melbourne and in London. Two
records one hour apart, at the end of daylight saving, have the same time
today. In UTC they are different.

`utc_iso_to_local()` is not used here. For a time with an offset that is not
UTC, it gave a result that was incorrect by that offset. E1 corrects it.

### 4.7 A log for each Service (urgent and important, first after the MVP)

The project lead moved this work out of the MVP on 2026-12-29, to limit the
scope. It is the first Epic after the MVP. Until then:

- A log has the records of all Services of a process, as today. The Dashboard
  and the Recorder identify the process, and not the Service.
- The name of the logger is in each record. It helps a person, but no code
  uses it to select records, because names are not unique.
- When two Services in one process have the same name, each record is
  published, stored and shown two times.
- After E11, records that are already stored keep the topic of the process. The
  Log page asks for both topics, so a person can still read them.

The design for E11 follows.

The documents already describe the correct design. Each Service has a log
topic, `{namespace}/{host}/{pid}/{sid}/log`. See `service.md`, `message.md`,
and section 7.3, "Logs", of `s_03`. `ServiceImpl` sets `topic_log`, but no
code publishes to it. All loggers use the topic of the process, `.../0/log`,
and `process.py` lists that as a defect. E11 makes the source agree with the
documents.

- *One logger for each Service.* Python keeps one logger for each name, so
  two Services with the same name share it. They then share a level, and each
  record is published two times. E11 makes one logger for each Service
  instance, with one handler, its own level, and its own `topic_log`.
- *All Services, not only Actors.* The logger moves from `ActorImpl` to
  `ServiceImpl`. The Registrar is a Service and not an Actor, and gets one.
- *Records of the process.* Code with no Service, such as the connection to
  the MQTT server, continues to use `.../0/log`. Service id 0 is the process,
  so that topic is then correct for these records.
- *Modules.* A `_LOGGER` of a module does not know its Service, and stays a
  logger of the process. Code in a Service that uses `_LOGGER` changes to
  `self.logger`, first in the Registrar and the PipelineElements.
- *Handler errors.* `process.py` publishes the traceback of a message handler
  to `.../0/log`. If the handler is a method of a Service, the traceback goes
  to the log of that Service.
- *Services that are not registered.* These have no service id, and use the
  log of the process. The `Storage` in HyperSpace is an example.
- *Dashboard.* The Log page subscribes to the topic of each selected Service,
  and one time to the topic of each process. Thus no record is hidden, and
  each line names its Service, or the process.
- *Older senders.* Their records arrive on `.../0/log`, which the Log page
  shows as records of the process.
- *Recorder.* The default filter already matches all these topics. There are
  more topics for each host, so E11 measures the LRU size of 128 topics again.

In a prototype on 2026-12-29, two Services with the same name had independent
levels. One record was published one time, to the topic of its Service.

### 4.8 One store for the Recorder and StoreForward (after the MVP)

The project lead set this direction on 2026-12-29. There is one storage
mechanism. `Storage` becomes the "Store" in StoreForward, with specialized
Implementations if they are necessary. StoreForward can then forward the
records of the Recorder across a link that is not always available (P13).

```
Recorder ─────► Storage ─────► StoreForward ─────► Forward
             sqlite: file:      position for      http:// mqtt://
                             each destination     otlp:// (new)
```

*Today.* The store of StoreForward is a set of directories. A segment is a
file of 64 MB or less in an outbox, and its state is the directory that holds
it. Retry state is in memory. The roadmap of StoreForward already has SQLite
for that state.

*Start with File.* The project lead decided on 2026-12-29 that the alignment
starts with `StorageFileImpl`. `file:` is the first scheme that operates for
the Recorder and for StoreForward, because both can use the same files. The
other Implementations follow, with the same contract tests.

*Files that grow.* A log file of the Recorder grows continuously, as a
fragmented MP4 (fMP4) video file does. Tests on 2026-12-29 used the sender of
StoreForward, with no change, and a transport that only counts:

| Case | Result today |
|---|---|
| A file grows between scans | It is never sent, because the sender waits for a size that does not change |
| The file stops, and is sent | The sender moves it to `.sent/`, and the program that writes it continues to write there |

Thus StoreForward gets a second type of segment: a range of a file.

- The sender sends only the bytes after its position, to the end of the last
  complete unit. A unit is a line for records, and a fragment for fMP4. It does
  not move the file.
- Each range has a file number, an offset, a length and a sha256. The receiver
  adds it at that offset, and ignores bytes that it already has. If the offset
  is after the end of its file, it answers with the offset that it needs.
- `rsync` compares blocks, because any part of a file can change. That is not
  necessary here. The active file only grows, so an offset is enough.
- `SendJob` gets an optional offset and length. A range then goes through
  the HTTP and MQTT transports as a segment, with no change to the syntax.
  The meaning of a segment changes, so the `store_forward` version increases
  (section 4.9, "Protocol versions"). A range must be smaller than the limit
  of the transport.
- The active file closes at a maximum size, and a new one starts. A roll-up
  replaces only closed files that each destination has.

A prototype sent 20,200 records in 200 rounds. It lost 16 ranges and 13
answers, and returned to an old position 14 times. An incomplete last line was
present in each round. The two files were identical at the end. It sent 2.5 MB
for a file of 2.1 MB. The complete file in each round is 206 MB. The prototype
did not use the HTTP or MQTT transports.

*Forward the records.*

- The forwarder reads the records of one kind in arrival order, for all
  sources. It keeps a position for each destination and kind in the same
  `Storage`.
- The position increases only when the receiver answers that it applied the
  range. After an outage or a restart, the forwarder continues from it.
- An `update` or `redact` gets a new position, so a change to a record that
  was already sent is also sent.
- No record is copied to an outbox.
- A roll-up or `prune` must not remove records that a destination does not
  have yet. If space is short, the Recorder reports the conflict.
- A StoreForward store must be permanent, so `memory:` is not permitted.
- An application can still put a complete file in the outbox, as today.

*Directories for date and time.* The project lead gave this direction on
2026-12-30, for the files that StoreForward writes and reads. A StoreForward
DataTarget writes the hierarchy, and a DataSource reads it. The sessions for
StoreForward design it. This is a proposal for them:

```
LOCATION/HOST/CHANNEL/KIND/YYYY/MM/DD/HH/FILE
site_0/robbie/0/log/2026/12/31/23/2026-12-31_23-50-00-000000_17
```

- `KIND` is before the date. Each kind is then one tree, and can have its own
  expiry period.
- The hour is the last directory. A segment of 10 minutes gives six files in it.
  A directory for each minute would have one file at most.
- The name of a file has its complete start time and its number. A file that is
  moved can then be identified.
- Each time is UTC. A file that continues into the next hour stays in the
  directory of its start.
- A closed file of the Recorder gets this name when StoreForward sends it. The
  store of the Recorder does not change (D37).

*At each site.* The project lead added this on 2026-12-29. Each site has its
own MQTT server, Registrar, Recorder and `Storage`, and possibly StoreForward:

- The Recorder stores the records of its site, also when the link is down.
- StoreForward sends them later to a Recorder at another site, or with
  `otlp://` to an OpenTelemetry Collector.
- `s_03` already permits one OTelBridge for each site. Its output is `otlp://`,
  so a site has one path to OpenTelemetry, and not two.

*Forward schemes.* `StoreForwardMessage` is already the common class for the
transports. It becomes an Interface with Implementations, as its source plans.

| Scheme | Today |
|---|---|
| `http://` | Operates |
| `mqtt://` | Operates |
| `https://`, `mqtts://` | Not done. The documents limit HTTP to a LAN until it has TLS |
| `otlp://` | New. Sends records to an OpenTelemetry Collector |

*OpenTelemetry.* The OTLP 1.12.0 specification sets these limits:

- OTLP only sends. It has no query, so an OTLP `Storage` can `add`, but cannot
  `list`, `update` or `remove`. Thus OTLP is a Forward scheme. A `Storage` for
  OpenTelemetry needs a database that has a query. As an alternative,
  `sqlite:` or `file:` can keep records in the OpenTelemetry data model.
- A success answer means that the next server accepted the data. It is not an
  answer from the final receiver, and a retry can make duplicates. Thus
  `otlp://` gives a weaker promise than the other schemes, and the documents
  must say so.
- If the server accepts a part of a batch, the client must not send it again.
  The forwarder counts the rejected records and reports them.
- `s_03` permits one OTelBridge for each deployment or site, and keeps the
  OpenTelemetry SDK in it. `otlp://` is the output of that bridge, and not a
  second path.

*What E2 must do for this.* Four properties of the Recorder's functions for
records are hard to change later, so E2 includes them:

1. A payload can be bytes, and not only text
2. `read` (`list` until E3) gives the position of each record, and can start
   after a given position, with the oldest record first
3. Each `add`, `update` and `redact` gets a new, higher
   position in its sequence. A position is never used again. In a permanent
   store, this is also true after a restart. For File it is the file number,
   the offset and the number of the record (D29). A caller stores it, and does not interpret it
4. A caller can ask that data is on disk before the reply

### 4.9 Protocol versions

The project lead gave this rule on 2026-12-29. An incompatible change to an
Interface or its protocol increases the version in `protocol:version`. The
rule is for syntax and for semantics, and for each Aiko Services and
application protocol. A function or an optional argument that is added is
compatible, and does not increase the version (`s_02`).

| Protocol | Change | Version | Epic |
|---|---|---|---|
| `registrar` | History fields 7 and 8 change from monotonic numbers to UTC. The syntax stays, and the meaning changes | 2 to 3 | E5 |
| `recorder` | `record_stop` keeps the stored records. The documents say "forget" today. `add`, `read`, `list`, `update`, `redact` and `exit` are added | 0 to 1 | E3 |
| `storage` | No change in the MVP (D26) | 0 | |
| `store_forward` | A segment can be a range of a file, which an older receiver would put in its inbox as a complete file | 0 to 1 | After the MVP |
| `ec_producer`, `ec_consumer`, `hyperspace` | None | No change | |

- *The number 3.* A `registrar:3` was made on 2026-10-23, and reverted on
  2026-10-29. No release has it, so the number is available. That form had
  times in the live `add` and `remove`. This one has them only in the
  `history` reply (D1). Later work on the Registrar uses 4.
- *Same pull request.* The version, the `Protocol` list in the source, the
  documents and the tests change together with the behavior.
- *`s_02` names `record` already.* Its Recorder entry has
  `record(topic_filter)` and `stop(recording_id)`. The source has
  `record_start` and `record_stop` for those. T0.3 changes the entry. After
  D34, no function has the name `record`.
- *Different versions together.* A Service reports a Registrar with a
  different version as an error, and still registers. The new `ServicesCache`
  reads `registrar:2` too, and shows its history times as not known.
- *Discovery.* A `ServiceFilter` compares the complete protocol text. In a
  test on 2026-12-29, a filter for `recorder:1` did not find `recorder:0`, and
  a filter with no version found neither. That is correct here, because
  `recorder:0` has no `read`. The Registrar and the Dashboard ask for
  `recorder:1`.
- *A minimum version.* The project lead asked for this on 2026-12-30: a Service
  can need "at least" a version. It is after the MVP (section 9, item 27).
- *Log records.* These have no `protocol:version`, but E1 changes the form of
  their time, and E11 changes their topic. In the MVP, readers accept both
  forms (D15). E11 gives them a version, because programs will soon parse,
  analyze and process them.
- *Stored data.* The version of the `storage` protocol is for messages. The
  form of the data on disk is different, and gets its own version in E12. A
  new Implementation must recognize an older store. It then reads or
  converts the store, or refuses it with a clear report. It never changes it
  silently.
- *Data from the MVP.* A log record or a store with no version is version 0.
  For a log record, the first field shows if its time is local or UTC. Thus the
  MVP needs no more work for this.

### 4.10 Recorder metrics

The project lead asked for this on 2026-12-29. Each Aiko Services Actor or
Service must, in time, give basic metrics on its operation. The Recorder is the
first. `s_03` gives the rules: metrics are shared variables on the bus, use the
OpenTelemetry model, and only the OTelBridge has the OpenTelemetry SDK.

| Shared variable | Type, unit | What it shows |
|---|---|---|
| `metrics.records`, `metrics.received_b` | Counters | Input rate |
| `metrics.stored`, `metrics.stored_b` | Counters | Output rate |
| `metrics.not_stored`, `metrics.evicted`, `metrics.denied`, `metrics.errors` | Counters | Losses and faults |
| `metrics.pending` | Gauge, records | Records that wait to go to disk |
| `metrics.loop_delay_ms` | Gauge | How late a timer is. It shows an event loop that has too much work |
| `metrics.write_ms`, `metrics.restore_ms` | Histograms | Time for each operation |
| `metrics.topics`, `metrics.store_b`, `metrics.store_free_b` | Gauges | Size and space |
| `metrics.process` | `cpu_percent`, `rss_b`, `threads`, `open_files` | Resource usage |
| `metrics.sampled_utc`, `metrics.started_utc` | UTC | Age of the values, and the start of the counters |

- *Names and units.* These follow `s_03`: `_b`, `_ms`, and percent from 0 to
  100. Each one has a mapping to an OpenTelemetry metric. Resource usage uses
  the standard `process.` names, and the others use `aiko.recorder.`.
- *A value that is not available is absent*, and is never shown as zero.
- *Count in memory, publish on a timer.* Today the Recorder publishes its
  record count for each record. On the development Mac, that takes 2.1 µs of
  the 5.0 µs for each record. Two counters and one histogram in memory take
  0.2 µs. A sample of the process takes 7 µs.
- *Parameter.* `metrics_period` is 10 s by default, from 1 to 300. A person can
  change it at any time.
- *Counts are never read back from shared variables*, because a client can
  write to these. That is the rule in the Recorder today.
- *No feedback.* Metrics go to the state topic, and not to a log topic, so the
  Recorder does not record its own metrics.
- *One process, many Services.* CPU and memory are for the process. The
  documents say so, because other Services can share it.
- *For each Service, later.* The counters, the histogram, the process sample
  and the timer are in one module with no Recorder code. The design is for now
  only. E8 thus stays small, and does not make a framework for metrics. A
  separate session does that (D16), and can change this module.
- *History.* The MVP shows current values only. Stored metrics are a later
  record kind (section 4.5, "Record kinds after the MVP"), and must agree
  with `MetricsStore` in `s_03`.

### 4.11 Operation with the ProcessManager

`systemd` or `launchd` starts the ProcessManager, and the ProcessManager starts
all the other processes, in the order of its definition file. The example
definition is `main/daemon_supervisor/aiko_supervisor.json`:

| Order | Process | Today | Change |
|---|---|---|---|
| 0 | ProcessManager | Started by `systemd` or `launchd` | None |
| 1 | MQTT server (`mosquitto`) | A `systemd` service of its own | New entry, with `respawn.sh` |
| 2 | Registrar | First entry | With `respawn.sh` |
| 3 | Recorder | Not in this file | New entry, with `respawn.sh` |
| 4 | Applications, for example WhisPlay | Second entry | After the Recorder |

This order was tested on 2026-12-29, with a private MQTT server:

- *The ProcessManager stops.* It starts the three processes, and then cannot
  connect, because the MQTT server is not ready. It exits with status 0, and
  the three processes continue with no parent.
- *Correction.* `aiko.process.run()` has the option
  `mqtt_connection_required=False`, which tries again in the background. With
  it, the ProcessManager, Registrar and Recorder all operated.
  `respawn.sh` does not replace this one-line change: the ProcessManager would
  still exit, and leave its processes with no parent.
- *The other processes.* If the MQTT server is not ready, the Registrar and the
  Recorder exit, and `respawn.sh` starts them again.
- *Two MQTT servers.* A host that has `mosquitto` as a `systemd` service must
  stop and disable that service first, because both use the same port. The
  documents get these steps.
- *A process that fails.* The ProcessManager does not start it again, but
  `respawn.sh` does (D17). In a test, the Recorder, the Registrar and the MQTT
  server were each killed, and each one started again. When the wrappers were
  stopped, no process stayed.
- *Not confirmed.* Seven seconds after the MQTT server was killed, it operated
  again, but `aiko_registrar list` showed no Services. A longer test was not
  finished. T10.2 finds how long the Services take to connect again, and if all
  of them do.
- *Location of the script.* `respawn.sh` is in the repository, and not in the
  installed package. Thus the definition needs the path of a checkout.
- *Records before the Recorder.* The Recorder is the third process. Log
  records that the MQTT server, the ProcessManager and the Registrar send
  before it starts are not stored (P1: delivery is at-most-once).
- *A known sharp edge.* `g_03` says that a ProcessManager that exits leaves
  its processes, with no known cause. The first result above is one cause.

### 4.12 Update, redact and roll-ups

`update` and `redact` are in the MVP, and roll-ups are after it (D18, changed
by the project lead on 2026-12-29). All record kinds thus have CRUD.

*Update and redact (MVP).*

- *A change is a new record.* File adds a record that has the number of the
  changed record, and the new value or a redact mark. It does not change the
  old bytes, so rule 2 of section 4.15, "Damage and abrupt stops", stays true.
- *What a reader sees.* `list` and `read` apply the changes. An
  updated record keeps its place, source and times, gets the new value, and is
  shown as changed. A redacted record keeps its
  number, source and times, and shows `[redacted]` in place of its text.
- *A redact is final.* An `update` after a `redact` has no effect. In a test
  without this rule, 196 of 200 stores were wrong, because redacted records
  came back.
- *A second copy of each change.* Each change is also in the file `changes` of
  its kind, and both are flushed before the reply. If one is damaged, the
  other one is used. In a test without the copy, a damaged redact mark brought
  the text back in 60 of 60 rounds, and with it in none. `changes` also makes
  the start fast, and File can make it again from the sequence.
- *A redacted key stays known.* The Recorder ignores an `add` request with the
  key of a redacted `history` record. If not, the Registrar would store it
  again.
- *Memory.* The changes are in memory. A request has at most 4,096 of them. The
  Recorder changes the record in its ring buffer too.
- *Permission (P12).* FunctionGate denies `update` and `redact`, unless the
  Recorder runs with `--allow_change`. This is a command-line option only. The
  shared variable `allow_change` shows it, and a write to that variable has no
  effect. FunctionGate sends no reply, so a client reads the variable first.
- *Directly on the store.* Only `aiko_recorder update -b` and `redact -b` do
  this, because a person must ask for it (D23). They take the lock, and stop
  with an error if a Recorder holds it.
- *The text is gone from the files (D27).* With an added mark only, `grep`
  finds the old text. Thus `redact` also writes `*` over it, in the same
  number of bytes:

  ```
  (record 17 ... aiko/x/1201/0/log 27:password=hunter2 for robbie af8e0556)
  (redact 17 ... aiko/x/1201/0/log 27:*************************** 04671c1f)
  ```

  - *Each copy.* An updated record has its text in more than one place: the
    record, and each `update` in the sequence and in `changes`. `redact` writes
    over all of them.
  - *The mark comes first.* It has the place of each copy, and is flushed in
    both files before the first text changes. After a stop in the middle, the
    Recorder completes the work at its next start.
  - *Trust the place, and not the word.* A power failure can leave a part of
    the old and new command words, such as `redord`. The mark says where the
    line is, and the Recorder writes the complete line again.
  - *The size stays the same*, so each index stays correct.

  Tests simulated 10,000 power failures during a redact, and 4,000 of them had
  updated records. No redacted text was shown, and no other record changed.
  After the start, none of the text was in the files. With only the first copy
  written over, text stayed in 2,966 of 4,000 rounds.
- *What `redact` cannot do.* A copy that StoreForward sent, a backup, and old
  blocks in an SSD or SD card can still hold the text. The command says so.

*Roll-ups (after the MVP).* This design is a start, and needs a review before
the work begins.

- *Roll-up.* A roll-up replaces old records with a summary, as one atomic
  operation. File writes a new file, and then renames it. For `log`, there
  is one summary for each log topic, level and hour, with the count and the
  first and last times. DEBUG and INFO records go first, and WARNING and
  ERROR records last. Summaries have their own kinds, `log_roll_up` and
  `history_roll_up`, with the same CRUD, and are permanent.
- A roll-up starts by command (`aiko_recorder roll_up`), by the age of records
  (`roll_up_age`), or at low space, before storage stops. The oldest records
  go first.
- It operates on each kind, so that a busy kind does not cause a roll-up of a
  quiet one. For File, it replaces only closed files.
- *Companions.* `roll_up` can get two companions. `downsample` keeps some of
  the records, for example one for each minute, and is useful for metrics.
  `prune` removes records and keeps no summary. It operates when a person asks
  for it, and for the limits below.

*Limits (D38, after the MVP).* Logs, metrics and traces must not fill a file
system. The MVP stops storage at `storage_free`, and the cost is that new
records are not stored. At 10 log records each second, the store grows about 130 MB each
day, or 1.8 GB in two weeks. The decision is:

- A maximum size of the store always applies. An expiry period applies only if
  a person sets it.

These points are a proposal, and need a review before the work begins:

- Only complete, closed files are removed, the oldest first. The active file
  stays. This is a second exception to rule 2 of section 4.15.
- Each kind has its own limits, so that many logs do not remove the history of
  the Registrar.
- A mark records each removal. A reader and `doctor` then do not report the
  absent records as damage.
- An incorrect clock must not remove records. The expiry period uses arrival
  times, so it waits after a jump of the clock. The maximum size uses no time.
- A file that StoreForward did not send yet needs a rule (section 4.8).
- `storage_free` stays as the last protection, because other programs can also
  fill the file system.
- The default of the maximum size is not decided.

### 4.13 Shared variables

The project lead added G7 on 2026-12-29. The important Parameters, metrics,
state, progress and limits of a Service are shared variables. The Dashboard
and other user interfaces show them, for monitoring and for operation. The MVP
does this for the Recorder and the Registrar only, with few variables.

| Type | Recorder | Registrar |
|---|---|---|
| Parameters, which include the limits | `reply_limit`, `write_period`, `storage_free`, `metrics_period`. `lru_cache_size` and `ring_buffer_size`, as today | `removal_time`, `restore_count`, `restore_duration` |
| State | `storage.state`: `none`, `restoring`, `storing`, `stopped` or `fault`. `storage.damaged` and `storage.lost`, the records that File found damaged or absent. `storage.url`. `registrar`, the primary that it follows | `lifecycle`, as today. `recorder`, the Recorder that it uses. `history.state`: `none`, `restoring` or `restored` |
| Progress | `metrics.pending` | `history.count`, the records in memory. `history.pending`, the removals that are not stored yet. `history.not_stored` |
| Metrics | Section 4.10, "Recorder metrics" | `service_count`, as today |

- *Only a Parameter can be changed.* A write to another variable has no effect,
  and the Service publishes the value in force. The Recorder already does this
  for a size that is out of range.
- *Published on change.* State and progress are published when they change, at
  most one time each second. Metrics are published each `metrics_period`.
- *Not available is absent.* For example, `recorder` is absent while the
  Registrar has no Recorder. It is never an empty value.
- *Names.* A dotted name groups the variables, and units follow `s_03`.
- *Dashboard.* The Dashboard already shows the shared variables of the
  selected Service, and can change them. Thus G7 needs no new page. G8 gives
  the Recorder a page of its own (section 4.14, "Recorder Dashboard page").
- *Not in the MVP.* Shared variables for each other Service, new views of them,
  the history of a value, and alarms.

### 4.14 Recorder Dashboard page

The project lead added G8 on 2026-12-29. The Recorder has a page today,
`recorder_plugin.py`. It shows the topics, a table of variables and the log,
and it can start and stop a recording. E9 makes it a page for operation, with
a status, charts and control. The source of all its values is the shared
variables (G7).

*What the page answers.* The design follows the questions of a person who
operates the system, in this order:

1. Does the Recorder operate, and does it store all records?
2. If not, what is the cause, and how much was lost?
3. How near is it to a limit?
4. How does it change with time?
5. What can I change, and did the change apply?

*Views.* The first line below the title is the status, and it is the same in
all views. `v` and `V` select the next and the previous view, as on the page of
the power manager.

| View | Question | Content |
|---|---|---|
| Summary (first) | 1, 2, 3 | Rates, losses, limits as bars, resource usage, and the log of the Recorder |
| Charts | 4 | Records each second (received, stored), delays (event loop, write), CPU and memory |
| Topics | 1 | Each recorded topic, the records that it holds, and its newest record, as today. The filters |
| Settings | 5 | Each Parameter, with its value, its permitted range and its unit |

The Summary view, with example values:

```
AikoServices: localhost:1883                               Press "?" for help
Service: host/1234/1: recorder                         [Summary]  1 of 4
WARNING  Records were not stored: 12 in the last minute      sampled 4 s ago

Records         Now        Total      Limits            Used
  received    10.2 /s     884,210     Topics       #######---   96 of 128
  stored      10.0 /s     884,190     Disk         ######----   62%, stop at 90%
  not stored   0.2 /s          20     Waiting      #---------   14 records
Delay                                 Process
  event loop      3 ms                  CPU           4.1%
  write           8 ms                  Memory       48 MB
Storage: storing   file:~/.aiko_services/recorder/aiko/     Up 3 d 2 h
-----------------------------------------------------------------------------
(log of the Recorder)

keys: v view  r record  R stop  Enter details  L log level  H help  D back
```

*Status.* A pure function makes the status from the shared variables. The first
rule that applies gives the result:

| Status | Rule |
|---|---|
| `NO DATA` | No new sample in three times `metrics_period` |
| `FAULT` | `storage.state` is `fault` or `stopped` |
| `WARNING` | Records were not stored, a damaged or absent record was found, a topic was evicted, or an error occurred, in the last minute, or between the last two samples if `metrics_period` is longer. Or the free disk space is less than 1.5 times `storage_free` |
| `NOT STORING` | `storage.state` is `none`, because a person selected `--no_store` |
| `OK` | None of these |

The status always has a word and a reason. Color only helps, and is never the
only sign. A bar uses ASCII characters, so it operates on each terminal.

*Rates and time.*

- A rate is the difference between two counters, divided by the difference
  between their two `metrics.sampled_utc` values. Both times are from the clock
  of the Recorder (P4).
- The age of a sample is the local time since the page saw it change. The page
  does not compare its clock with the clock of the Recorder.
- If `metrics.started_utc` changes, the Recorder started again. The counters
  then start from zero, so the page shows no rate, and the chart has a gap.
- A value that is absent is shown as `-`, and never as zero.

*Charts.*

- The Dashboard has one chart today, in the page of the power manager. It has
  zoom, a window that moves, and a series for each number key. It uses the
  names of that page, so another page cannot use it.
- E9 moves it to a module of the Dashboard, `chart.py`, which gets its series
  and panels as arguments. The page of the power manager then uses that module,
  and its tests show that it does not change. The alternative is a second
  chart, which P10 forbids.
- The Recorder publishes only current values. Thus a chart starts empty when a
  person first selects the Recorder, and the page says so. The samples stay
  when the person changes the view or the size of the terminal. They have a
  bound of 4,320, which is 12 hours at 10 s, and the oldest go first (P9).

*Control.*

- *Change a Parameter.* In the Settings view, `Enter` opens a dialog with the
  value and the permitted range. The dialog refuses an incorrect value before
  it sends anything. The ranges come from `recorder.py`, and are not copied.
- *Command, then observe (P3).* After a change, the page shows `waiting`. When
  the shared variable has the new value, it shows `applied`. If that does not
  occur in 5 s, it shows `not applied` and the value in force.
- *Start and stop a recording.* `r` and `R`, as today. `R` asks for a
  confirmation, and says that stored records stay (D12). The help text of today
  says that they are forgotten, and E9 corrects it.
- *See the records of a topic.* In the Topics view, `Enter` opens the Log page
  for that topic, with its earlier records (E7). It replaces the pop-up of
  today, which shows at most 16 records.
- *No control of the process.* To stop or start the Recorder is the work of the
  ProcessManager, which has its own page.

*Structure.* It is the same as the other pages. `RecorderPage` makes each
decision, with no screen and no network. `RecorderFrame` draws. The page reads
the ECConsumer of the Dashboard, and makes no second one.

*Not in the MVP.* A chart of values from before the page opened, which needs
stored metrics. Alarms, a web page, many Recorders on one page, a search of
stored records, and the same page design for each other Service.

### 4.15 Damage and abrupt stops

The project lead asked for this on 2026-12-29 (D21). The store makes three
promises:

1. *A confirmed record is not lost* when the process or the system stops
   abruptly. Confirmed means that it was flushed to the disk
2. *A wrong record is not returned.* A damaged record is reported as damaged.
   CRC-32 does not find about one random error in 4,000 million
3. *Damage stays small.* It affects only the records in the damaged bytes, and
   the Recorder always starts and continues

No program can keep a record that a failed disk destroys. A second copy at
another place is the work of StoreForward, after the MVP.

**What can go wrong**

| Event | Effect on the files | Response |
|---|---|---|
| The process is killed or crashes | Records of the last period are absent. The last line can be incomplete | Rules 1, 2 and 4 |
| The system crashes, or the power fails | As above. Bytes after the last flush can also be zero, or wrong, in any order | Rules 1 to 4 |
| A write stops in the middle, the disk is full, or a flush fails | Part of a line. After a failed flush, the state of the file is not known | Rule 5 |
| A block of an old file becomes bad | Wrong bytes in a closed file | Rules 1 and 6 |
| A file, an index or the summary is removed or damaged | Records are absent, or a read goes to a wrong place | Rules 1 and 7 |

**Rules**

1. *Number and checksum.* Each record has a CRC-32 of its bytes, and a number
   that increases by one in the sequence. The checksum finds a wrong record.
   The number finds an absent one, also when a complete file is gone.
2. *Only add.* File never changes, shortens or removes bytes that it wrote. A
   `redact` is the one exception (D27). A
   repair can thus not make damage worse, and a person can examine it.
3. *Flush, then confirm.* A new file, and its name in the directory, are
   flushed before its first record. An `add` reply, and later StoreForward,
   use only records that are flushed. Thus a position that left the Recorder is
   never used for a different record. On macOS, `fsync` does not empty the
   memory of the disk, so File uses `F_FULLFSYNC` there.
4. *At start, examine the last file.* If each line is correct, File continues
   in it. If not, File leaves it as it is, and starts the next number. A new
   record never goes after damaged bytes.
5. *After a write or flush error, change the file.* File does not try the flush
   again, because a second flush can report success for data that is lost. The
   records that are not confirmed stay in memory, with a bound. File writes
   them again, with the same numbers, in the next file. A reader ignores a
   number that it already has. The state is `fault` until a flush succeeds.
6. *A read continues after damage.* It examines the checksum of each record. At
   a damaged line, it continues at the next line. The reply has a mark at that
   place, with the number of records that are absent. A person thus sees that
   the log is not complete.
7. *The index and the summary are never trusted.* File writes each index to a
   temporary file, flushes it, then changes its name. An index has its own
   checksum. It also has the size and the number of records of its file, so
   that File finds an index that omits a record. A record found with an index
   must have the correct checksum and source. If one of these is wrong, File
   makes the index again from the records.
8. *An abrupt stop is recorded.* A normal stop writes a stop mark. If it is
   absent at the next start, File stores a mark that says so, because the last
   records before it can be lost.

`aiko_recorder doctor` reads a complete store, reports each problem, and
changes nothing (section 4.16, "Command line"). `storage.damaged` and
`storage.lost` are shared variables, so that the Dashboard shows a problem.

**Evidence.** A prototype of rules 1 to 5 operated on the development Mac on
2026-12-29:

| Attack | Rounds | Result |
|---|---|---|
| The process is killed with `SIGKILL` while it writes | 60 | No confirmed record was lost. No kill left an incomplete line, so this test alone is not enough |
| Simulated power failure: bytes after the last flush are absent, zero or random | 3,000 | No flushed record lost, and no wrong record accepted |
| The last write is cut at each possible byte, then a start | 118 | No record lost. If File adds to the same file, as before D21, 114 new records are lost |
| Write and flush errors | 3,999 errors | 25,414 confirmed records, and none lost or seen two times |
| One byte changed in a closed file | 1,500 | No wrong record accepted, and at most two lost. Without the checksum, 398 wrong records were accepted |
| A block of 4 KB becomes zero | 1,500 | No wrong record accepted, and at most 49 lost. Each loss was reported |

The checksum costs 0.2 µs for each record. To examine 8 MB at start takes 67
ms. One flush took about 10 ms in this test, and 39 ms in an earlier one. The
prototype did not include rules 6 to 8, a real power failure or an SD card.
T3.11 tested the real Recorder, with all the rules, on the Mac: 200 stops with
`SIGKILL`, and no confirmed record lost ([record form](record_form.md), section
7). A real power failure and an SD card wait for a Raspberry Pi.

*If a flush is slow on an SD card.* A flush stops the event loop while it
operates. If T3.12 measures more than 50 ms for the usual flush, a writer
thread with a bounded queue does the writes. `write_period` can also be
longer.

### 4.16 Command line

The project lead asked for this on 2026-12-29 (D22). Today `aiko_recorder` only
runs the Recorder. It becomes a command with sub-commands, as
`aiko_hyperspace` and `aiko_registrar` are:

| Sub-command | Function | When |
|---|---|---|
| `run [TOPIC_PATH_FILTER]` | Run the Recorder | MVP |
| `exit` | Stop the Recorder. `respawn.sh` starts it again | MVP |
| `list [SOURCE ...]` | List the sources: kind, number of records, first and last time | MVP |
| `read [SOURCE ...]` | Show records, as `tail` and `tail -f` do | MVP |
| `doctor` | Examine the store and the Recorder, and report each problem | MVP |
| `add SOURCE KEY VALUE` | Create one `history` record | MVP |
| `update NUMBER VALUE` | Change the value of a stored record | MVP |
| `redact NUMBER ...` | Hide the text of stored records, permanently. It shows them, and asks first, unless `--yes` is given | MVP |

- *One name (D35).* A sub-command has the name of the function that it uses.
  `add`, `read`, `list`, `update`, `redact` and `exit` are functions and
  sub-commands. `run` and `doctor` are sub-commands only. `record_start` and
  `record_stop` are functions only in the MVP, because `run` has a
  `TOPIC_PATH_FILTER`.
- *The Recorder, or the store (D23).* `list`, `read`, `add`, `update` and
  `redact` use the running Recorder. With `--bootstrap`, `-b`, they use the
  store directly, with no Recorder and no MQTT server. The option has the same
  name and meaning as in `aiko_storage_file`:

  | | Default | With `-b` |
  |---|---|---|
  | `list`, `read` | Ask the Recorder | Read the files only, with no lock. Safe while a Recorder operates |
  | `add`, `update`, `redact` | Ask the Recorder. `update` and `redact` need `--allow_change` | Take the lock, then write. If a Recorder holds the lock, stop with an error |

- *No automatic change to `-b`.* If no Recorder answers in the timeout, the
  command stops with an error that names `-b`. It does not use the store.
- *`run` and `doctor` have no `-b`.* `doctor` always reads the files, and never
  writes.
- *`list` and `read` are different.* In the other commands, `list` shows the
  entries that exist. Here these are the sources. `read` shows what is in them.
- *No default (D39).* With no sub-command, the command shows its help. An
  unknown word is an error.
- *`exit`* is a new function of the `Recorder` Interface, and is on the allow
  list. It replaces `stop`, which a client can send today and which is then
  refused. Thus this gives a client no new power.

**`read`**

```
aiko_recorder read                               newest 10 records, all sources
aiko_recorder read -n 50 -f                      newest 50, then follow
aiko_recorder read -f --level WARNING            problems, as they occur
aiko_recorder read "aiko/robbie/+/+/log"         one host
aiko_recorder read --since 15m --grep "timeout"  the last 15 minutes
aiko_recorder read --since 09:00 --until 09:30   a period of today, local time
aiko_recorder read --kind history registrar      Services that are gone
aiko_recorder read -b --since 3d --level ERROR   the files, with no Recorder
```

| Option | Function |
|---|---|
| `--count`, `-n` | Newest N records that agree with all filters. 10 by default, or `all` |
| `--follow`, `-f` | Continue with new records until Ctrl-C |
| `SOURCE ...` | Topic paths, with the wildcards `+` and `#`. All sources by default |
| `--kind`, `-k` | `log` by default, or `history` |
| `--since`, `--until` | A date/time, a time of today, or an age such as `15m`, `2h` or `3d` |
| `--level`, `-l` | This level and the more serious ones |
| `--grep`, `-g`, and `--ignore_case`, `-i` | Text that agrees with a regular expression |
| `--utc` | UTC, and not local time |
| `--number` | Show the number of each record, for `update` and `redact` |
| `--json` | One JSON object on each line, always in UTC, for other programs |
| `--bootstrap`, `-b` | Read the store directly, and not through the Recorder |
| `--store` | With `-b`, a store at a different location |
| `--timeout`, `-t` | Seconds to wait for the complete reply. 5 by default |

- *Through the Recorder.* `read` sends the function `read`. A reply has at most
  `reply_limit` records, and the command applies `--until`, `--level` and
  `--grep` to them. If the reply was limited, the command says so, because
  older records can also agree with the filters.
- *With `-b`,* it reads the store of this host, also when the Recorder or the
  MQTT server does not operate. It never writes, also not an index. There is no
  `reply_limit`, so it can search the complete store.
- *`-f` through the Recorder* subscribes to the live topics, then asks for the
  earlier records, and removes duplicates. It uses the class of the Log page
  (section 4.4, "Dashboard log"), which T3.9 makes and E7 uses. It is for
  `log` only.
- *`-f` with `-b`* calls `read` of the store with the last position, two times
  each second, and goes to the next file when one closes. A new record appears after
  `write_period` and at most 0.5 s more.
- *It uses the index.* In both cases, with a `SOURCE`, only the files that
  have it are opened. With `--since` or `--until`, the first and last arrival
  times in the summary show which files to ignore.
- *Time.* `--since` and `--until` compare the arrival time. If the clock of
  the Recorder's host jumped, the result can be incomplete. `doctor` reports a
  jump.
- *A record with no level*, such as a traceback, stays in the output of
  `--level`. To hide it could hide the fault.
- *Marks stay visible.* `process ended`, `records absent` and `abrupt stop`
  appear in their place. With `--json` they have their own type.
- *Changes.* With `-f`, a change to a record that is already on the screen is
  shown as a new line, with its number.
- *Wildcards.* `topic_matcher()` compares only the first and last levels of a
  `+` filter, so it cannot be used here. T3.9 adds a correct one.

**`doctor`**

`doctor` changes nothing, and can operate while the Recorder does. Each line
has `OK`, `WARNING` or `FAULT`, and each problem has advice. The exit status
is 0, 1 or 2, for a script or a monitor.

| Area | What it examines |
|---|---|
| Location | The store exists, its owner and permissions, and the free space with `storage_free` |
| Records | Each checksum, each number, incomplete lines, and records seen two times |
| Files | A file that is absent, empty or larger than its limit |
| Index, summary and `changes` | Each agrees with its records. If not, the Recorder makes it again |
| History of stops | Abrupt stops and jumps of the clock, with their times |
| Recorder | One operates, it holds the lock on this store, its version, `storage.state`, and the records not stored |

- `--quick` examines the location, the last file, the index sizes and the
  Recorder. Without it, `doctor` reads each record.
- `--json` gives the same result for a program.
- An incomplete last line is normal while a Recorder holds the lock. `doctor`
  then ignores it.
- *No repair.* A lost record cannot be made again, and rule 2 of section 4.15,
  "Damage and abrupt stops", forbids a change of old files. The Recorder makes
  an index again by itself.
- `doctor` uses the function `check` of the Recorder's own functions, for
  example `check`, so that it operates for `sqlite:` also.

**Evidence.** A prototype on 2026-12-29 tested the two parts with the most
risk. The selection of a sub-command was correct in seven cases, which include
`aiko_recorder -l 2 -r 2` and a wrong word. A reader with no lock followed
another process that wrote 19,522 records in 70 files. It got each record one
time, and in order.

## 5. Epics and tasks

Epics are done in the order of their numbers. Each Epic is a separate pull
request. It ends with a conclusion, then a stop for review.

| Epic | Result | Goals | Needs | Design |
|---|---|---|---|---|
| **MVP** | | | | |
| E0 | Specification | All | | Section 4, "Design" |
| E1 | UTC log records at the source | G1, G4 | E0 | 4.6 UTC log records at the source |
| E2 | A safe store for records, with no MQTT server | G1 | E0 | 4.2 Store, 4.15 Damage and abrupt stops |
| E3 | Recorder persists and restores log records | G1, G7 | E1, E2 | 4.1 Recorder functions, 4.13 Shared variables, 4.16 Command line |
| E4 | Each Service follows the current primary Registrar | G2 | E0 | 4.3 Registrar history |
| E5 | Registrar history | G2, G3, G7 | E3, E4 | 4.3 Registrar history, 4.13 Shared variables |
| E6 | Change stored records | G1 | E5 | 4.12 Update, redact and roll-ups, 4.16 Command line |
| E7 | Dashboard log view | G4, G5 | E3, E5 | 4.4 Dashboard log |
| E8 | Recorder metrics | G6 | E3, E7 | 4.10 Recorder metrics |
| E9 | Recorder Dashboard page | G6, G7, G8 | E7, E8 | 4.14 Recorder Dashboard page |
| E10 | Proof, operation and documentation | G1 to G8 | E0 to E9 | 4.11 Operation with the ProcessManager |
| **After the MVP** | | | | |
| E11 | A log for each Service. Urgent and important | | MVP | 4.7 A log for each Service |
| E12 | SQLite and memory Implementations of `Storage` | | E2 | 4.2 Store |

E1 is before E3, so that the store never holds local times. E6 is after E5,
because `aiko_recorder add` uses the function `add`, which E5 makes. E7 is after
E5, because the History pane uses the result of E5. E9 is after E8, because
the page shows the metrics. Both are before E10, so that the final tests use
them.

*Old numbers.* Before 2026-12-29, the numbers were different. Some messages and
notes still use them:

| Old | New |
|---|---|
| E2 | E2, E3 and E6 |
| E3 | E4 |
| E4 | E5 |
| E5 to E10 | E7 to E12 |
| T2.20, the parser | T2.1 |

### How each Epic ends

The conclusion has these parts:

1. *Summary.* What changed, and what is not done.
2. *Evidence.* Tests, measurements and their results, with the failures.
3. *Lessons learned.* What was learned in each stage: requirements,
   specification, design, implementation, tests and deployment. An incorrect
   assumption in this plan is a lesson too.
4. *Changes to the Constitution and the documentation.* Each lesson has one
   result from the table below, with its evidence (G5). "No change" is a
   permitted result, and has a reason.

| Lesson | Where it goes |
|---|---|
| A design decision that needs a durable reason | An ADR |
| A new principle, or a change to one | An ADR that the project lead approves (G2). A new principle is first a candidate in `p_02` (G4) |
| A rule that the source cannot obey today | A deferred amendment, and not a rule (G3) |
| A trap for a developer or an agent | A sharp edge in `g_03`. Remove a sharp edge that the Epic corrected |
| A change to a protocol or an Interface | `s_00` or `s_02` |
| A lesson about tests | `e_06` |
| How to use or operate a function | The concept documents in `documentation/` |
| Work that is not in this Epic | Section 9, "Follow-up work, not in this MVP", of this plan |

- Documentation of the changed behavior is in the pull request of the Epic.
- Changes to the Constitution are proposals, in a separate pull request, with
  an entry in `constitution/log.md`. The project lead decides each one.
- The next Epic starts after the project lead has decided. If a lesson changes
  the design of a later Epic, this plan changes first.

*Candidates.* The work on this plan already gives these lessons. None is a
decision, and the Epic must confirm each one:

| Epic | Candidate |
|---|---|
| E1 | Date and time on the bus are UTC, also in log records. The order of records uses one clock (P4) |
| E2, E12 | All Implementations of an Interface pass the same contract tests (P7, `e_06`). `StorageFileImpl` had no unit tests, and five defects |
| E4 | Each Service follows the current primary Registrar, and one that is no longer the primary quiesces (P4, P5). Two secondaries can both become the primary (sharp edge until corrected) |
| E5 | An incompatible change, in syntax or semantics, increases the protocol version (D8). `s_02` has the rule for a changed Interface, but does not say that a change of meaning is included |
| E5 | A Service that keeps state for others stores and restores it through the Recorder (ADR of E0) |
| E7 | A handler that is added after the `ServicesCache` is ready does not get Services that are already registered (sharp edge until corrected) |
| E8 | Each Actor or Service gives basic metrics on its operation, with OpenTelemetry names (`s_03`, and possibly a principle). Not all comply today, so it is first a deferred amendment (G3) |
| E3, E5, E8 | The important Parameters, state, progress, limits and metrics of a Service are shared variables (G7, `s_03`). Not all Services comply today, so it is first a deferred amendment (G3) |
| E10 | A ProcessManager that cannot connect at start exits and leaves its processes. `g_03` has this as a sharp edge with no known cause |
| E11 | Each Service has its own log topic. Service id 0 is the process (`s_00`) |
| After the MVP | One storage mechanism for the Recorder, HyperSpace and StoreForward (ADR, P10 and P13) |

### E0. Specification
- T0.1 Requirements, wire forms and shared variables in `recorder.md` and
  `registrar.md`
- T0.2 An ADR for D1 to D28, the convergence argument and the principles
  table of section 10, "Review of 2026-12-29". The number is claimed in the
  change that lands it (next free: 031)
- T0.3 Update `s_02` (Recorder and Registrar entries) and the journal. This
  is a constitution change, in its own pull request
- T0.4 The record form on disk, with its number, checksum and marks. It
  includes the lines for `update` and `redact`, which E2 reads and E6 writes.
  The forms of the index, the summary and each shared variable. Each one has
  examples that a test can use
- T0.5 A playbook for each of E1 to E10 (section 11, "Execution guide"). The
  project lead approves each playbook before its Epic starts

### E1. UTC log records at the source (D3)
- T1.1 Correct `utc_iso_to_local()` for `Z` and for an offset that is not UTC
- T1.2 Log formatter: UTC on the bus, local time on the console
- T1.3 `display_time()` with milliseconds, and `display_log_record()`
- T1.4 `LogUI` and the Recorder page show local time, or UTC with `--utc`
- T1.5 Tests in two time zones, at a change of daylight saving, and with
  records from an older sender. Update the documents
- T1.6 One test helper for all Epics: a private MQTT server on a free port, a
  namespace of its own, and processes that it stops by process id. Start from
  `test_registrar_election.py` and `test_mqtt_reconnect.py`

### E2. A safe store for records (G1)
- T2.1 Faster `parse()` and `generate()`, and the quote correction (D24). Do
  this first, in a commit of its own, because all of Aiko Services uses them:
  - *Speed.* `parse()` copies the rest of the payload at each value today. A
    prototype that copies nothing was 2 times faster for one record, and 6
    times for a message of 66 KB.
  - *Same result.* The new `parse()` gives the same result or error as the old
    one, for at least 1 million random payloads. The prototype did, for 7.4
    million. The test keeps a copy of the old one.
  - *Quotes.* Today `generate()` writes the text `'q'` with no length, and
    `parse()` then gives `q`. Text that starts with a quote gets a length. An
    older receiver already reads that, so no protocol version changes.
  - *Not included.* The keyword problem of section 9, item 16, changes results
- T2.2 The Recorder's functions for records, as a small Interface with one
  Implementation, above `Storage` of today (section 4.2, "Store"). `Storage`
  and HyperSpace do not change. The Implementation is a parameter of the
  contract tests, so that E12 can use them with no change
- T2.3 The four properties that StoreForward needs (section 4.8,
  "One store for the Recorder and StoreForward"), in the contract tests. The
  tests include a stop and a start
- T2.4 The sequence of files, with rules 1 to 5 of section 4.15, "Damage and
  abrupt stops". Tests close a file, stop, start, and move the clock back.
  The order and the positions stay correct in each case
- T2.5 Rules 6 to 8: marks for damage, the index and the summary, the stop
  mark, and the function `check`
- T2.6 Tests for names from the bus: `..`, an empty name, a control character,
  a long name, and two names that differ only in upper and lower case. No name
  makes a file
- T2.7 Damage tests, which run with the unit tests. They cut the last write
  at each byte, simulate a power failure, change bytes and remove each file.
  They also inject an error in each write, flush and change of name. A fixed
  seed makes each failure repeatable. Each test must fail when its rule is
  taken out
- T2.8 A reader accepts the lines for `update` and `redact`, which E0
  specifies, before E6 writes them. Tests use lines that a test makes

### E3. Recorder persists and restores log records (G1, G7)
- T3.1 Correct `remove_message_handler()`, with tests for wildcard and binary.
  Tests send a message after a handler is removed. When filters overlap, a
  record is stored one time
- T3.2 `recorder:1`, with tests for the versions (section
  4.9, "Protocol versions")
- T3.3 Recorder writes, restores a bounded number of ring buffers at start,
  and publishes what it did not store. Tests change `storage_free` to stop
  storage and start it again, and do not fill a disk. E8 adds the other
  metrics
- T3.4 The Recorder stores the time of the sender, and also its arrival time
- T3.5 One sender and one reader of replies, in `main/response.py` (D36).
  `RecordStore.list()` becomes `read()` (D35).
  `read` for `log`, with `reply_limit`, and
  `aiko_recorder read` as its first client. `list` for the sources, with
  the same limit.
  Tests change `reply_limit` while the Recorder operates. Correct
  `do_request()` for a lost `(item_count N)`. Tests lose each message of a
  reply
- T3.6 The Recorder's shared variables for state (section 4.13, "Shared
  variables"). Tests write to a variable that is not a Parameter
- T3.7 The form of a reply: at most 64 records in each message. Tests use text
  that ends with a colon, has quotes, new lines and parentheses, or is empty.
  One test stops the receiver for 1 s, with 4,096 records
- T3.8 End marks from `.../0/state`. Tests use the same topic path for two
  processes
- T3.9 The command line of section 4.16, "Command line": `run`, `exit`,
  `list` and `read`. Tests cover each option, the
  earlier forms of the command, `-b` with and with no Recorder, and `-f` while
  files close. A test proves that no command uses the store without `-b`. Make
  the class that merges live and earlier records, with no screen. Correct
  `recorder.md` and the text in the Dashboard page
- T3.10 `aiko_recorder doctor`, with a test for each line of its table in
  section 4.16, "Command line". The shared variables for damage
- T3.11 Abrupt stops with the real Recorder: `SIGKILL` at random times during a
  high log rate, at least 200 times. On a Raspberry Pi with an SD card, remove
  the power at least 20 times. The project lead agrees to the host first.
  `aiko_recorder doctor` and a list of confirmed records prove the result
- T3.12 Measure the rate, memory, disk use and time of a flush on a Raspberry
  Pi, with 128 active sources and 20,000 old ones. Include the start, the size
  of the summary, and a read of a source with few records in many files

### E4. Each Service follows the current primary
- T4.1 `ServicesCache` changes to a new primary with no `(primary absent)`
- T4.2 Registrar demotion from primary to secondary, and its MQTT will, as
  tested in section 4.3, "Registrar history"
- T4.3 Integration tests: one primary and two secondaries, stop the primary,
  then stop the demoted Registrar. One primary stays, and all Services follow
  it. Add the restart of the MQTT server, and 20 rounds, because the defect
  depends on time

### E5. Registrar history (G2, G3)
- T5.1 Registrar stamps UTC in history with `datetime_now_utc_iso()`, makes
  each history message with `generate()` as it does for `add`, and
  `list --history` shows local time (`--utc` for the stored form)
- T5.2 `add` and `read` for `history`. Tests send the same
  records again, and records in a different order
- T5.3 `do_discovery()` with a local source in the Registrar. Tests give the
  local and the MQTT source the same events, and compare the handler calls
- T5.4 Registrar stores removals within `removal_time`, sends the records
  that wait again, and restores with its two limits. Tests change
  `removal_time`, `restore_count` and `restore_duration` while the Registrar
  operates
- T5.5 Recorder follows the primary Registrar with `do_discovery()`
- T5.6 `ServicesCache` merges history with no duplicates, and refreshes it:
  - It asks for the Services first, then for history with a deadline. A test
    loses one history message, and all Services are still known
  - History has its own response topic, so that a late reply is not lost
  - A live removal has no times. The history record gives them later
  - When the history is full, the oldest record goes, and not the newest
- T5.7 Integration tests with a real MQTT server: kill and restart each of
  the Registrar and the Recorder, in both orders. Promote
  a secondary, and demote a primary
- T5.8 `registrar:3` (section 4.9, "Protocol versions"). Tests use a Service
  of version 2 with a Registrar of version 3, and the opposite
- T5.9 The Registrar's shared variables for state and progress (section
  4.13, "Shared variables")

### E6. Change stored records (G1)
- T6.1 `update` and `redact` in the `RecordStore`, and as functions of the
  Recorder
  (section 4.12, "Update, redact and roll-ups"). Tests compare a store with a
  simple model, after random changes and many starts. They also damage each
  copy of a change, send a change with no permission, and store a redacted key
  again. They search the files for the redacted text,
  also after a stop in the middle and for a record with updates
- T6.2 The commands `add`, `update` and `redact`, and the option
  `--allow_change`. Tests cover each command with a Recorder, with `-b`, and
  with `-b` while a Recorder holds the lock

### E7. Dashboard log view (G4, G5)
- T7.1 One teardown path for each page: quit, resize and crash
- T7.2 Discovery of the Recorder with `do_discovery()`. Tests cover a Recorder
  that starts before, and after, the Dashboard, and one that restarts
- T7.3 Log model: merge, order, duplicates and limits, with no screen. It
  starts from the class of T3.9
- T7.4 Log page for zero, one or many Services, with one subscription for each
  different log topic
- T7.5 Selection in the History pane, with start and stop times
- T7.6 Options, status label, help text and unit tests. Tests change
  `log_count` and `log_duration` while the page is open

### E8. Recorder metrics (G6)
- T8.1 Specify each metric: name, type, unit and OpenTelemetry mapping.
  Compare the names with the current OpenTelemetry conventions
- T8.2 The common module, `main/utilities/metrics.py`, with unit tests that
  have no MQTT server. Replace `documentation/concepts/utilities/metrics.md`.
  Before the merge, the project lead moves the local file with that name, or
  `git` refuses to update that checkout
- T8.3 The Recorder uses it, with `metrics_period`. It stops the publication
  of a count for each record
- T8.4 Load test on the development Mac and on a Raspberry Pi. It increases
  the rate until records are lost, and shows which limit occurs first
- T8.5 Measure the cost of the metrics. The accepted cost is less than 2% of
  the maximum record rate
- T8.6 Review the defaults with the project lead (D11), from the results
- T8.7 Write how to find a bottleneck in `recorder.md`

### E9. Recorder Dashboard page (G6, G7, G8)
- T9.1 A mock of each view with example values, on 80 by 24 and on 132 by 43
  characters. The project lead approves the design before the next task
- T9.2 `RecorderPage`: status, rates, limits and the four views, with no
  screen. Tests cover each status rule, a restart of the Recorder, an absent
  value and a sample that is too old
- T9.3 Move the chart to `chart.py`. The tests of the power manager page pass
  with no change to what they assert
- T9.4 `RecorderFrame`: the views, the keys and the help text. Tests draw each
  view on a real terminal at both sizes, and with an empty shared state
- T9.5 Control: change a Parameter, and start and stop a recording. Tests show
  `applied`, `not applied`, and a value that the dialog refuses
- T9.6 A person uses the page with a Recorder that operates normally, has low
  space, and is killed and started again. Update `recorder.md` and
  `dashboard_plugin.md`

### E10. Proof, operation and documentation
- T10.1 System test of G1 to G8 in a separate namespace
- T10.2 Fault tests: a real small file system that becomes full, a damaged
  store, two Recorders, MQTT server restart, a high log rate
- T10.3 The MQTT server, Registrar and Recorder in `aiko_supervisor.json`, each
  with `respawn.sh`, in the order of section 4.11, "Operation with the
  ProcessManager". The ProcessManager waits for the MQTT server. Tests start
  the full definition with no MQTT server ready, and kill each process
- T10.4 Update the ReadMe of `daemon_supervisor` and `production_instance.md`,
  with the steps for a host that has `mosquitto` as a service
- T10.5 Correct `recorder.md`, `registrar.md`, `dashboard.md` and `share.md`.
  Add release notes
- T10.6 Review the conclusions of all Epics together. Make sure that each
  lesson has a result, and that `g_03` has no sharp edge that this work
  corrected

### E11. A log for each Service (urgent and important, first after the MVP)
- T11.1 Logger for each Service in `ServiceImpl`, with its own topic and level.
  One handler for each logger
- T11.2 Registrar and PipelineElements use `self.logger`. Examine each other
  `_LOGGER` in a Service
- T11.3 Handler tracebacks go to the log of the Service
- T11.4 `LogUI` uses the topic of the Service and the topic of the process,
  and each topic one time
- T11.5 Tests: two Services with the same name, two with different names, one
  that is not registered, and a record from an older sender
- T11.6 Correct `dashboard.md`, `dashboard_plugin.md`, `process.md` and
  `logger.md`
- T11.7 A version for the form of a log record, so that a program can parse it.
  Specify the fields, and their OpenTelemetry mapping in `s_03`
- T11.8 Examine which records are still on the topic of the process, and
  report if a context variable is necessary (D14)

### E12. SQLite and memory Implementations of `Storage` (after the MVP)
The project lead moved this Epic out of the MVP on 2026-12-29. It is for
HyperSpace and for the Recorder.

The project lead asked for this on 2026-12-29. SQLite operates exactly as the
File Implementation does, and passes the same tests. Each Implementation has
performance measurements. `StorageMemoryImpl` has the same rule, but it is not
permanent.

Status on 2026-12-29: `storage_sqlite.py` does not exist in the source, in a
branch, or in the git history. The File Implementation has no unit tests, and
`test_hyperspace.sh` uses commands that `aiko_hyperspace` no longer has. Thus
the tests that both must pass are the first task.

- T12.1 The contract tests from E2 also get the functions for HyperSpace. The
  Implementation is a test parameter, so each test operates on File, SQLite
  and memory, with no change. Only the tests of a restart do not apply to
  memory
- T12.2 A version for the stored form of each `Storage` Implementation, before
  a later task changes that form. Tests open a store of each earlier version
- T12.3 Correct the File defects in the table below, each with a contract test
- T12.4 Index of links in `StorageFileImpl`, in place of the search and of
  `tracked_paths`. Tests include a crash, two processes, links to a Category,
  storage that exists, and a time that does not depend on the size
- T12.5 `StorageMemoryImpl`, for records and for HyperSpace. It is the
  smallest Implementation, and shows that the contract tests do not depend
  on files
- T12.6 `StorageSQLiteImpl`, for records and for HyperSpace. One
  transaction for each operation, so that a failure leaves no partial change
- T12.7 `storage_url` selects the Implementation (`file:`, `sqlite:` or
  `memory:`). Today HyperSpace always makes `StorageFileImpl` and ignores
  `storage_url`
- T12.8 HyperSpace tests with each Implementation. For File and SQLite: create,
  stop, start, and compare the restored tree
- T12.9 One benchmark for File, SQLite and memory, on the development Mac and
  on a Raspberry Pi. A new Implementation joins it with one more parameter

File behavior, tested on 2026-12-29:

| Operation | Result | Contract |
|---|---|---|
| `add` after a `destroy` | The new path joins the last line of `tracked_paths`. Two records become one | Defect. Correct it |
| `destroy` a Category that has entries | The contents of its entries stay in storage, and in `tracked_paths` | Defect. Correct it |
| `add` a name that exists | Reports an error, but leaves an unused file | Defect. Correct it |
| `add` with no parent Category | Raises `FileNotFoundError`. `create` reports an error | Defect. Report an error |
| `str()` | Raises `AttributeError` | Defect. Correct it |
| `update` | Not implemented, and an entry keeps only its name | Same in both. A separate task for both |

File performance on the development Mac, median milliseconds for each
operation. SQLite and memory have no result yet:

| Entries | `create` | `add` | `link` | `list` all | `destroy` |
|---|---|---|---|---|---|
| 100 | 0.46 | 0.40 | 0.16 | 2.3 | 24 |
| 1,000 | 0.60 | 0.46 | 0.15 | 22 | 221 |
| 3,000 | 0.49 | 0.68 | 0.16 | 64 | 633 |

`destroy` becomes slower with the number of entries, because it searches the
whole tree for other links. With 10,000 entries it takes 2.0 s, and almost all
of that is the search. Also, `add` and `destroy` read all of `tracked_paths`,
which takes about 1 ms at 10,000 entries. A faster search (`os.walk` and
`readlink`) takes 0.9 s, but still becomes slower with each entry.

*Design: an index of links.* Next to each target, a small file lists the links
to it. `destroy` reads only that file, and removes the target when no link
stays. Measured with a prototype on 2026-12-29, in milliseconds:

| Entries | `add` today | `add` with index | `destroy` today | `destroy` with index |
|---|---|---|---|---|
| 100 | 0.36 | 0.41 | 23 | 0.42 |
| 1,000 | 0.48 | 0.35 | 205 | 0.67 |
| 3,000 | 0.63 | 0.40 | 615 | 0.43 |
| 10,000 | 1.27 | 0.36 | 2,002 | 0.42 |

- 60 random runs, each with 60 operations, gave the same visible tree as today.
  Today 90 files stayed in storage with no link. With the index, none did.
- The time depends on the number of links to the target, and on the number of
  entries in a Category that `destroy` removes. It does not depend on the
  number of entries in storage.
- The index is on disk, because other processes can change the same storage. It
  holds the real directory of each link, and not the path that a person used.
- `destroy` examines each link in the list before it uses it. A line is
  written before its link is made. Thus a crash can leave a line with no link,
  which has no effect, but not a link with no line.
- `tracked_paths` is then not necessary. Storage that exists gets its index
  one time, with one search.
- A link that a person makes with `ln` is not in the index. A `check` command
  finds and corrects that.
- A Category that has a link to itself stays in storage, as today.
- For SQLite, a database index on the target of a link gives the same result.
- The prototype did not test a crash, two processes, links to a Category, or
  storage that exists.

## 6. Default settings

| Setting | Default | Reason |
|---|---|---|
| `restore_count`, `restore_duration` | 256 records, `*` | More than a Dashboard asks for (32), and a short burst at start |
| `log_count`, `log_duration` | 256 records, `*` | Several screens |
| Stored records, all kinds | Permanent in the MVP | D6, D38. At 10 log records each second, about 130 MB each day, from the record form in section 4.2, "Store" |
| `storage_free` | 10% | Storage stops before the file system is full |
| `reply_limit` | 4,096 records | The size of the Registrar's history in memory |
| `write_period` | 1 s | A small loss after an abrupt stop, with one flush each period. T3.12 measures it on an SD card |
| `metrics_period` | 10 s | The normal cadence in `s_03` |
| `removal_time` | 5 s | Time to collect many removals into one request |
| Store location | `~/.aiko_services/recorder/<namespace>/` | No convention exists. `--store` changes it, and selects the Implementation |

Each setting is a command-line option. All except the store location are
Parameters, which a person can change at any time. For the Registrar and the
Recorder they are shared variables, as the Recorder's sizes are today. For the
Dashboard they are keys on the Log page.

## 7. Open questions

The project lead answered Q1 to Q20 on 2026-12-29, and Q21, about the removal
of old records, on 2026-12-30 (D38). The review of E3 on 2026-12-30 gave two
new questions. Each one changes the contract:

| # | Question | Recommendation |
|---|---|---|
| Q22 | When storage is `stopped`, records are not stored, and `read` does not show that they are absent. R2 says that a reader sees it. Is a mark necessary? | Yes. Use a number for each record that is not stored, as the Recorder does when too many records wait. `read` then shows `records absent` |
| Q23 | Each client can add filters with `record_start`, with no maximum. Is a maximum necessary? | Yes, 64, as for the sources of one request. The Recorder refuses more, with a warning |

## 8. Risks

| Risk | Response |
|---|---|
| Writes delay the Recorder's event loop on an SD card, or a read of a source with few records opens many files | One write to one file each `write_period`, an index for each closed file, and a measurement in E3. If it is too slow, a writer thread with a bounded queue |
| A host starts with an incorrect clock, so UTC times are wrong | Order never depends on them. Recorded as evidence for a Time Source |
| The Recorder's own errors create more log records | A limited report rate, and a test |
| A client asks for too much | The Recorder's own maximum, and checked arguments |
| The file system becomes low on space, and storage stops | The Recorder reports it, and publishes the number of records that it did not store. At about 130 MB each day, 10 GB is about 75 days. The limits of D38 and roll-ups come after the MVP, and `redact` makes no space |
| A Raspberry Pi with no clock battery starts with an old time, which then jumps | The order of records is the order in the file, and never the time. `DURATION` can give too few or too many records until the clock is correct, so `COUNT` is the limit to trust |
| The MQTT server drops messages for a slow receiver, with no error to the client | Many records in each message, a count in each reply, and a deadline. The client shows the part that arrived |
| E4 changes the election of the Registrar, which each Service depends on | The design gets a review before the code. Integration tests use a real MQTT server. Fable 5.2 reviews the design, and Opus 5.6 writes the code (D19) |
| An abrupt stop or a bad disk damages the store, and nobody knows | A number and a checksum for each record, eight rules, and damage tests (section 4.15). The Dashboard shows the damage |
| Logs cross an unreliable link and some are lost | Operate one Recorder at each site, so that the records are stored where they are made. After the MVP, StoreForward at each site can send them to other sites, or to OpenTelemetry. Live logs that cross the link can be lost, which is acceptable (the P13 exception) |

## 9. Follow-up work, not in this MVP

Four items start immediately after the MVP. The first is a critical security
correction of `Storage` and HyperSpace, item 30 (D41). The second is the repair of
the same two, item 25 (D33). It is small. The third is the limits of the
store, item 28 (D38). The fourth is urgent and important:
**E11, a log for each Service** (section 4.7). E12 is next. The other items
are:

1. Identity of a restarted Service (D4, DA-2)
2. A Time Source, and the review of the 2026-10-29 decision (D1)
3. Secondary Registrars that hold history, and an election that promotes only
   one secondary. E4 corrects the result, and not the cause
4. The other record kinds in section 4.5, "Record kinds after the MVP", in
   the same store and view. Metrics for each other Service use the module
   from E8
5. ProcessManager improvements. This is a separate Claude Code session with a
   series of focused Epics (D17). It includes how to start a failed process
   again, with an increasing delay, and then `respawn.sh` is not necessary
6. Shared memory for `StorageMemoryImpl` (section 4.2, "Store")
7. One store for the Recorder and StoreForward (section 4.8)
8. Metrics for all of Aiko Services: performance, resource usage and telemetry.
   This is a separate Claude Code session with a series of focused Epics (D16).
   It starts from the results of E8 and from `s_03`
9. More than one Recorder in a namespace, with replies that are merged
10. Roll-ups (section 4.12)
11. Shared variables for operation in each other Service, and better views
    of them in the Dashboard and in other user interfaces (G7)
12. Services that die while no Registrar operates. The Recorder can know that
    such a Service was registered and did not return. The design is not
    complete: the key of the record, how long to wait, and a record form that
    the Recorder must then know
13. Retention for each kind of record (section 4.5, "Record kinds after the
    MVP")
14. The Dashboard as a Service (P6). Today it is not registered, so its
    Parameters are not shared variables
15. More for the Recorder page: charts of stored metrics, alarms, many
    Recorders, and a search of stored records (section 4.14)
16. `parse()` and a length prefix. A value with a length must be data, and
    never a keyword or a quoted text. This changes the parser for all of Aiko
    Services, so it needs its own review. The MVP avoids the case, and T2.1
    does not change it
17. `aiko_repl`. It is not work of this session, and it has its own plan (D25)
18. `Storage` keeps the details of a Dependency, reports each error, and does
    not depend on the current directory. The absolute top-level `.root` is part
    of the design, and stays. This is for HyperSpace, and can need
    `storage:1`. For `sqlite:` and `memory:`, `Storage` also needs functions to
    read and write what is in an entry, because there is no file to open
19. Names of shared variables with more than two parts, in `ECProducer`. A
    client of today refuses such a name, so its design must include older
    clients. If this comes before E8, the names can be `metrics.process.*`
20. `do_request()` and `do_command()`: a default timeout, the part of a reply
    that arrived, and the removal of the message handler. Then each caller of
    them in Aiko Services
21. A sub-command `rename` for `Storage`, HyperSpace and Category. HyperSpace
    must change its memory and its `Storage` together
22. One set of names in all of Aiko Services: `run` enters the event loop, and
    `exit` ends the process. `start` and `stop` are for an activity in a
    process that continues. Today `Service.stop()` ends the process. This
    changes `FUNCTIONS_FRAMEWORK`, the Display, the power manager, ADR-025 and
    protocol versions
23. `_repeated_record()` in `logger.py`. When a repeated record has `%`
    arguments, the line `Repeated message count` is lost, and Python prints a
    `TypeError`. The message changes and the arguments stay. E1 found this,
    and it is older than E1. Corrected on 2026-12-30, before T2.1
24. `_repeated_record()` compares the message before Python puts the `%`
    arguments in it. Thus `"Frame %d"` with 1 and then 2 is one repeated
    record, and the second text is lost. The project lead decides if the
    complete text must be compared
25. `Storage` reads `_hyperspace_/tracked_paths` for each new entry. A byte in
    it that is not UTF-8 text stops all new entries, and `Storage` does not
    flush it. E2 found this. The record store puts a damaged one aside
    (section 3, "Start and stop", of [record form](record_form.md)).
    HyperSpace has the same problem and no repair. *This starts immediately
    after item 30 (D33).* The work is: `Storage` reads the list so that a
    damaged line does not stop it, writes and flushes it safely, and can make
    it again from the entries. Tests of damage are part of it. The record store
    then does not need its own repair

26. One sender and one reader of replies for all of Aiko Services (D36). The
    code that reads `(item_count N)` exists in `do_request()`, `ECConsumer`,
    `ServicesCache` and the Dashboard's `ListRequest`. The reply topic has three
    names: `topic_response`, `topic_path_response` and `response_topic`. The
    first one agrees with `topic_in` and `topic_out`. Two forms stay, because
    their meaning is different: `add` changes a copy that stays current, and
    `response` answers one request. The replies of a Pipeline are part of the
    review. Do this with item 20
27. A minimum version in discovery. One number is not enough. A higher
    number is an incompatible change, so "at least 3" would accept a version 4
    that is not compatible. A compatible addition does not change the number, so
    a client cannot ask for it. The proposal is a second number: a client that
    needs `recorder:3.2` accepts `3.5`, and refuses `3.1` and `4.0`. It changes
    `ServiceFilter`, which compares the complete text today, and thus each
    Service
28. The limits of the store (D38): a maximum size for each kind, which always
    applies, and an optional expiry period. Section 4.12 has the decision and a
    proposal. *This starts immediately after item 25, and before E11.*
    Tests of an abrupt stop during a removal are part of it
29. The default sub-command of `aiko_registrar` (D39). To remove it breaks
    hosts, scripts and ProcessManager definition files that operate today. It
    needs its own plan and schedule, with a period in which the short form still
    operates and shows that it is deprecated
30. **Critical, security: a safe posture for `Storage` and HyperSpace (D41).**
    *This is the first work after the MVP.* Today, each client of the MQTT
    server can change or stop them. Section 9.1 has the scope

Items 19 to 22 are from the review of E0. Each one is separate work with its
own pull request, and in a different session.

Item 7 needs its own design and review. The proposed order is:

- `StoreForwardMessage` becomes an Interface with Implementations.
- StoreForward sends ranges of files that grow, with fault tests on the HTTP
  and MQTT transports.
- StoreForward forwards the `file:` records of a Recorder to a second Recorder.
- StoreForward keeps its state in `Storage`, first with `file:`, with no change
  for the user. `sqlite:` follows.
- The same ranges send fMP4 files. The StoreForward roadmap already has fMP4.
- `otlp://` becomes the output of the OTelBridge.

### 9.1 The safe posture of Storage and HyperSpace (item 30)

`aiko_storage_file run` and `aiko_hyperspace run` get `--safe` and `--unsafe`. The
safe posture accepts only the functions that read: `list`, `dump` and
`set_log_level`. The ProcessManager has this already, with FunctionGate, and
publishes the posture as `safe`. The same form applies here.

The posture belongs to the Implementation, and the option only selects it. Thus
each program that composes `StorageFileImpl`, `HyperSpaceImpl` or `CategoryImpl`
has it. An option of the command alone does not protect them.

These are the ways in that the work must close. "Measured" is a test on a
private MQTT server on 2026-12-30.

| Way in | Result today | Evidence |
|---|---|---|
| The `in` topic of `Storage` and HyperSpace | `create`, `destroy`, `remove`, `update` and `exit` operate for each client | From the source |
| The `in` topic of each Category. HyperSpace registers one Actor for each | `add` put an entry in a Category, and HyperSpace did not take part | Measured |
| The `control` topic | `(remove entries.example)` removed a Category from the memory of HyperSpace. The disk still had it | Measured |
| A pathname that is not in the storage directory | `destroy` removes a symbolic link anywhere that the process has permission | From the source |
| An `ECConsumer` or `ServicesCache` of a Service that is not registered | It subscribes to a topic that starts with `None/`. A client put a false value in the cache of an `ECConsumer`. No function call is possible | Measured for `ECConsumer`, from the source for `ServicesCache` |

The last one stays after the correction in `ServiceImpl`, because `share.py` makes
these topics itself. No code in this repository uses them in this way today.
The correction belongs in `share.py`, so that each Service has it.

- *The commands of a person do not change.* `--bootstrap` reads and writes the
  disk directly, with the permissions of that person.
- *HyperSpace still writes to its own `Storage`.* That is a call in the same
  process, and FunctionGate examines only messages from the MQTT server.
- *Tests:* each way in above, in the two postures, with a private MQTT server.
- *The default is `--safe`, immediately* (the project lead, 2026-12-30). There is
  no period of deprecation, because the security problem is more important than
  compatibility here. `aiko_hyperspace create`, `add`, `update`, `remove` and
  `destroy` are thus refused until a person starts HyperSpace with `--unsafe`.
  The release notes and the commit messages say so. A refused command tells the
  person why, and names `--unsafe`. The documents that start HyperSpace or
  `Storage` change in the same pull request.
- *This is an exception for security.* Other changes to a command that is in a
  release still need a period of deprecation (D39).

**A general check of topics.** Each subscription of a Service goes through
`add_message_handler()` of the Process, also one that does not use `ServiceImpl`.
Thus it is the correct place for a second layer of protection:

1. The source of a topic is correct. `ServiceImpl` does this today. `share.py` must
   use the topic path of the Process for a Service that is not registered.
2. `add_message_handler()` of the Process refuses a topic that is None, empty,
   or has `None` as a level. It raises an error, because this is a defect in the
   code. To ignore it hides the defect. `publish()` of the message layer
   does the same check: today it accepts `None/out`.
3. A test examines each topic that the Services of this repository subscribe
   to.

The check does not know who sent a message, or if a function is destructive.
FunctionGate and the safe posture do that. A filter that a client gives, for
example to `record_start`, gives a refusal and not an error that stops the
handler.

## 10. Review of 2026-12-29

Claude Fable 5.2 reviewed the complete plan on 2026-12-29, at the project
lead's request. G8 and E9 were added after it. The review read the Design
Principles, `g_04`, `s_02`, `s_03` and the source of the Recorder,
`Storage`, the Registrar, discovery and the process. Each correction is in
its design section. This section is the record.

### 10.1 Effects on other parts of Aiko Services

| Part | Effect | Where |
|---|---|---|
| `Storage` and File | `Storage` does not change (D26). The Recorder's functions for records are new work. Names from the bus never become file names (D20) | Section 4.2, T2.2, T2.6, T2.4 |
| HyperSpace | No change. A Recorder in the same directory would show its files in HyperSpace, and could lose them | D26. The Recorder has a directory of its own |
| Process and logs | E1 changes the time in each log record on the bus, for each Service and each reader. Readers accept both forms (D15). E11 changes the topic | Sections 4.6 and 4.7 |
| Registrar | A new version, a demotion, and a change to the MQTT will. The will changes with a disconnection and a new connection, as the promotion does today | Section 4.3, E4 |
| `ServicesCache` | Each Service that uses discovery gets the correction of E4 | T4.1 |
| StoreForward | The MVP changes no StoreForward source. E2 keeps four properties that it needs later, and a file closes at 8 MB, which is less than its limit of 64 MB. It follows one sequence for each kind (D20) | Section 4.8, T2.3 |
| OpenTelemetry | Nothing in the MVP imports the SDK (REQ-24). Names and units follow `s_03`. `s_03` builds the OTelBridge on the Recorder, and this plan does not prevent that | Sections 4.8 and 4.10 |
| Metrics | A small module for now (D16). REQ-14 and D6 did not agree on retention for metrics. D38 corrects this | Section 4.5 |
| ProcessManager | One option, so that it waits for the MQTT server. `respawn.sh` for each entry (D17) | Section 4.11 |
| Dashboard | It is not a Service today, which P6 says it is. Its Parameters are keys, and not shared variables | Section 9, item 14 |
| `s_02` | Its Recorder entry uses the name `record` for a different function | T0.3 |

### 10.2 Design Principles

| Principle | How the design complies | Gap, or point to watch |
|---|---|---|
| P1 | All requests are one-way messages. No function returns a value on the bus. Loss is counted and shown | A reply can be incomplete. The label on the Log page says so |
| P2 | One writer for each store. All calls are on the event-loop thread | Disk writes are on that thread. T3.12 measures them on an SD card. A writer thread is the response if they are slow |
| P3 | Each request has a response topic and a deadline. State is observed as shared variables (G7) | `do_request()` has no default deadline, so each call gives one |
| P4 | History merges by union on a key. No clock is compared across hosts. The demotion uses the order of announcements from one MQTT server | E4 corrects the result of the election, and not its cause |
| P5 | Discovery by protocol in all three directions. The source of a history is a protocol name | A history for each Service waits for DA-2 |
| P6 | The Recorder is an Actor, and is discovered and observed as other Services are | The Dashboard is not a Service today |
| P7 | `RecorderImpl` has a `Storage`. Implementations are pluggable. The Recorder Interface gets six functions, each with one purpose (D34) | `Storage` has 10 functions. The number in P7 is a guide (D26) |
| P9 | Each buffer has a bound and a policy: ring buffers, the LRU cache, replies, open files, keys, history that waits, and disk space | Mailboxes have no bound today. In the MVP, disk use has a limit but no removal. D38 adds the removal |
| P10 | One set of functions for all kinds, one record form, one storage mechanism, and the functions of `utc_iso8601.py` again | None. `Storage` does not change (D26) |
| P12 | Each function is on the allow list by its name, and `update` and `redact` only with `--allow_change` (D34). Names from the bus are checked. No data from the bus is evaluated | Each client on the bus can store and read history, as it can read the live log. The answer is CP-C |
| P13 | Records stay at their site. Live logs across a link use the recorded exception. StoreForward moves records later | After the MVP |

P8 does not apply. No rule of the Design Principles changes in this MVP. The
candidates in section 5 become proposals only when an Epic confirms them.

### 10.3 Corrections that the review made

- Each request gets its own response topic and a deadline (section 4.1).
- Names from the bus are checked before they become file names (sections 4.1
  and 4.2). Before this, a topic level of `..` could write outside the store.
  D20 later removed names from the bus from all file names.
- The start of the Recorder, its open files and its memory of keys have bounds
  (section 4.2).
- The Registrar marks each record stored or not stored, and tries again at
  least each 60 s (section 4.3). Before this, a lost reply left a removal
  out of the store until the next Recorder started.
- Services that die while no Registrar operates moved out of the MVP. No goal
  needs them, and three parts of the design were not complete.
- The record form on disk and the size of `Storage` became questions. D24
  and D26 answered them.

### 10.4 Second review, by test

Claude Opus 5.6 reviewed the plan again on 2026-12-29. The first review read
the plan against the principles and the source. This one tested the statements
with the most risk, with real processes and a private MQTT server.

| Statement examined | Result | Change |
|---|---|---|
| Demotion gives one primary | Correct, in 3 of 3 rounds. Today: two primaries, in 3 of 3 | Evidence in section 4.3 |
| A reply of 4,096 records arrives | Not always. The MQTT server drops messages for a slow receiver | 64 records in each message (section 4.1, T3.7) |
| `(response TEXT)` carries each log record | No. Text that ends with a colon fails | Source and time are before the text (section 4.1) |
| A lost history message has a small effect | No. The client then knows no Services, for all time | Services first, and a deadline (T5.6) |
| The time to start does not increase with the store | Incorrect for one file for each source. It increases with the number of sources | D20 |
| A topic path is one run of a process (D4) | No, from the source and not from a test. A host uses a process id again | End marks (section 4.2, T3.8) |
| A crash loses at most one period | Not true if the power fails, in the first design. D21 flushes each period, and a prototype passed the tests | Section 4.15 |
| Unit tests pass before the work starts | Yes, at commit `b4fe2f3`: 1,833 passed, 11 skipped, 6 expected failures, in 76 files | The baseline for each Epic |

Not tested: a Raspberry Pi (`aiko01` did not answer), Services that follow the
primary after a demotion, and the integration tests.

### 10.5 Two ways to keep records in files

The project lead selected B on 2026-12-29 (D20). The measurement used the
development Mac, with 800,100 records from 20,129 sources, and the files in the
memory of the operating system. A and B did the same work, and gave the same
records.

| | A. One file for each source | B. One sequence of files for each kind |
|---|---|---|
| Start, with 128 ring buffers of 128 records | 90 ms | 101 ms |
| Newest 256 records, one busy source | 0.4 ms | 0.3 ms |
| Newest 256 records, five active sources | 1.5 ms | 6.8 ms |
| Newest 256 records, one source with few records | 0.1 ms | 17.3 ms, from 5 files |
| Disk, 200,000 records from 20,000 sources | 80 MB | 33 MB |
| One flush to the disk of 128 active sources | 672 ms | 39 ms |
| Arrival order over all sources (D3) | A merge of files, with a number in each record | The order in the sequence |
| StoreForward, later | A position for each source, and it must find new sources | One position |
| Names from the bus | Become file names, and need a rule | Are data |
| A damaged file | Affects one source | Affects each source in that file |
| Remove or roll up one source, later | Replace its files | Write shared files again |
| Look at one source with usual tools | `tail` | `grep` |
| Code | No index | An index and a summary |

*A correction.* An earlier table here said that A starts in 1,630 ms and B in
42 ms. The two did not do the same work, and A had a slow directory layout.
The time to start is thus not a reason for B.

*The reasons for B.* It keeps the arrival order with no clock. StoreForward
follows one position. Sources only increase, because each process that sends a
log record is a new one, and E11 adds a source for each Service. The price is
the code for the index, and slower reads of a source with few records.

### 10.6 What E0 corrected

E0 wrote the contracts, and tested each form with the source of `b4fe2f3` on
2026-12-29. Some forms in sections 4.1 to 4.16 were not correct or not
complete. The contracts have the corrected form, and where the two are
different, the contract applies. The project lead decides on this list in the
review of E0.

| # | This plan says | The contract says | Reason |
|---|---|---|---|
| 1 | The reply to `add`, `update` and `redact` is `(item_count N)`, with no more messages | `(item_count 1)`, then `(response (KIND COUNT))` | `do_request()` waits for N messages after `(item_count N)`. In a test, it never called its handler |
| 2 | `redact` writes `*` in the same number of bytes | One `*` for each character, then spaces | The length counts characters. For text that is not ASCII, `parse()` read one value too many |
| 3 | `redact` changes the command word of each copy | `update` keeps its word. `history` becomes `redact` and two spaces | `history` has one letter more, and the size must stay the same. A redact is final, so an `update` with `*` has no effect |
| 4 | The mark has the place of each copy | File also examines each place before it writes | When `changes` is made again, its lines move. Without the examination, 1,804 of 2,000 rounds damaged a different line |
| 5 | An index is written to a temporary file, and then its name changes | The rename is to the real path of the entry | A rename to the entry of `Storage` replaces the link |
| 6 | A number increases by one in the sequence | After an abrupt stop, the numbers continue 200,000 higher, and the summary has a line for that start | A lost file, a cut file or a kill made the same number go to two records. `redact` then changed the wrong one |
| 7 | `metrics.process` has `cpu_percent` and others | `process.cpu_percent` and similar names | `ECProducer` accepts names of two parts at most |
| 8 | `exit` is a new function of the Recorder | The same, and `stop` is not on the allow list | One function has one name. Storage, HyperSpace, Category and the ProcessManager have `exit` for this function |
| 9 | T3.4 stores the time of the sender also | The time of the sender is in the text only | The form of D24 has one time. After E1 the text starts with the other one, in UTC |
| 10 | A reply shows marks and changes, with no form for them | One optional value, `FLAG` | A program must know a mark from a record |
| 11 | A source is checked for length and control characters | It also cannot end with a colon | It is first in a list, and `parse()` then reads a keyword |
| 12 | `read` and `list` get names of sources | For `log`, a name can also have `+` and `#` | `aiko_recorder read` has them, and could not send them |

| 13 | `read` for `history` gives no time | It gives the arrival time | `aiko_recorder read --kind history --until` needs it |
| 14 | `redact` writes over the record and each `update` | Also over a second copy, or a part of a line, from before a write error | Text stayed in 3,213 of 5,000 rounds |
| 15 | The index has the lines of each source | It also has the lines with no source, and the number of absent records | If not, a read with the index does not show marks |
| 16 | A Registrar that is demoted keeps its history | It also clears its directory, and records no removal | One Service could be in the history two times. This comes from reading, and E4 tests it |
| 17 | The Recorder has a store of its own | It refuses a copy of a store, until its top-level `.root` is changed | That link is absolute, so a change to the copy changed the original |

Items 6 and 13 to 17 are from the review by Claude Fable 5.2 on 2026-12-29. It
had 17 findings. All were accepted, and none needed a new goal or a new Epic.
Its last finding stays as a risk: with `reply_limit` more than 64,000, a reply
has about 1,000 messages, and a slow receiver can lose some.

The contracts also give three limits that this plan did not have. A source or a
key has at most 256 characters. A request has at most 64 sources. `storage_free`
is from 0 to 99.

### 10.7 The project lead's review of E0

The project lead made these decisions on 2026-12-29:

| Subject | Decision | Where |
|---|---|---|
| Names of shared variables | `process.cpu_percent` in the MVP. More than two parts is separate work | Section 9, item 19 |
| Timeouts | Each request has one, and each client has a rule for a reply that is not complete | `recorder.md`, "After a timeout". Section 9, item 20 |
| `LENGTH` in an S-expression | It counts Unicode code points. This is what `parse()` and `generate()` do | `s_00`, section 1.1, "Message encoding" |
| `rename` | Separate work, after the MVP | Section 9, item 21 |
| End of the Recorder | `exit()`, and `stop` is refused. The same names in all of Aiko Services are separate work | `recorder.md`, "Functions". Section 9, item 22 |
| Numbers after an abrupt stop | They continue 200,000 higher. 100,000 is not used, because it needs two more limits | Record form, section 3, "Start and stop" |
| `.root` | It is part of the design of `Storage`. After a store moves, one link is changed | Record form, section 2, "Files" |

A test of `do_request()` for this review found one more defect. When a
`response` was lost, the timeout operated. When `(item_count N)` was lost,
`do_request()` gave a complete and empty reply, and stopped its timeout. A
Registrar would then have no history, and show no problem. T3.5 corrects this.

## 11. Execution guide

Claude Opus 5.6 does most of this work, with Claude Sonnet 5.6 and possibly
Claude Haiku 5.5 for the smaller tasks. This section gives rules in place of
judgment. `g_04` has the same method for the Constitution, and its rules also
apply here. If a case is not in this section, stop and ask the project lead.

### 11.1 Rules

1. *Read only what the Epic needs.* The table in section 11.2 lists the
   sections. Read the playbook of the Epic, and the sharp edges in `g_03`. Do
   not load the complete plan.
2. *Make sure of each statement about the source.* This plan was correct for
   commit `b4fe2f3` on 2026-12-29. Read the lines again before you change
   them. If the source is different, stop and ask.
3. *The specification of E0 is the contract.* A message form, a record form
   on disk or a shared variable changes only after the project lead agrees.
4. *Write the test first.* For a defect, write a test that fails. For a new
   function, write the contract test. Then write the code.
5. *Record the tests that fail before your work.* Run the unit tests first,
   and list each failure in the pull request. Section 10.4 has the result for
   commit `b4fe2f3`. The StoreForward test fails at times, and that is known.
   Do not change or remove a test to make it pass.
6. *One task, then stop.* Opus stops after each task of E2 to E6, and
   after each Epic. No model starts the next Epic without approval.
7. *Keep the scope.* Do only what the task says. Put each new idea in section
   9, "Follow-up work, not in this MVP".
8. *Test processes are private.* Use `AIKO_NAMESPACE=aikotest` and an MQTT
   server on a port of its own. Stop only processes that you started, each by
   its process id. Never use a pattern. The project lead's Registrar and MQTT
   server operate on the same computer.
9. *Source rules.* No `async`. No write to `self.share`: use
   `ec_producer.update()`. No `eval`. A deadline on each request. A bound and
   a policy on each buffer. State changes only on the event-loop thread.
10. *Git.* Commit only the files that you name. Do not push, and do not open a
    pull request: the project lead does that. Do not open or change a `z_`
    file, or the project lead's local `metrics.py`.
11. *Report what is true.* Show each failure with its output. Say what was not
    tested, and what was not measured on a Raspberry Pi.
12. *Documents.* Use ASD-STE100, with zero on all seven counts of
    `documentation/tools/asd_ste100_lint.py`.

Stop and ask the project lead in each of these cases:

- A test cannot pass unless the specification changes.
- A change is necessary in a file that the playbook does not list.
- Two documents of the Constitution do not agree.
- A measurement does not meet its limit, for example on a Raspberry Pi.
- You are not sure that a process, a file or a topic is yours.

### 11.2 Epics, models and source

| Epic | Risk | Model | Review before the project lead | Read sections | Main source | Proof |
|---|---|---|---|---|---|---|
| E0 | High. All later work follows it | Opus 5.6 | Fable 5.2 | All | `documentation/concepts/`, `constitution/adr/`, `s_02` | Lint, and the project lead's approval |
| E1 | Low | Sonnet 5.6 | Opus 5.6 | 4.6 | `utilities/logger.py`, `utilities/utc_iso8601.py`, `dashboard/frames.py`, `dashboard/recorder_plugin.py` | Unit tests in two time zones |
| E2 | High. The record form is hard to change | Opus 5.6 | Fable 5.2, for the record form and the file layout only, which includes section 4.15 | 4.2, 4.8, 4.15 | `parser.py`, `recorder.py` | Contract tests, the damage tests, a stop and a start |
| E3 | High. Records must not be lost | Opus 5.6 | Opus 5.6, in a new session | 4.1, 4.2, 4.9, 4.13, 4.15, 4.16 | `process.py`, `recorder.py` | Tests with a real MQTT server, abrupt stops, and the Raspberry Pi tests |
| E4 | Highest. The election | Opus 5.6 | Fable 5.2, for the design, before any code. It includes the Services that follow the new primary, and a restart of the MQTT server | 4.3 | `registrar.py`, `share.py` | Integration tests with a real MQTT server |
| E5 | Medium | Opus 5.6 | Opus 5.6, in a new session | 4.1, 4.3, 4.9, 4.13 | `registrar.py`, `discovery.py`, `share.py`, `recorder.py` | Integration tests: kill and start each process, in both orders |
| E6 | Medium. It changes stored data | Opus 5.6 | Opus 5.6, in a new session | 4.12, 4.15, 4.16 | `recorder.py` | Comparison with a simple model, and stops in the middle of a redact |
| E7 | Medium | Opus 5.6 | Opus 5.6, in a new session | 4.4 | `ide/tui/dashboard/` | Unit tests of the model with no screen, then a test by a person |
| E8 | Low | Sonnet 5.6 | Opus 5.6 | 4.10, 4.13 | `utilities/metrics.py` (new), `recorder.py` | Unit tests, and a load test |
| E9 | Medium. The look needs the project lead | Opus 5.6 | None. The project lead approves the mock, and then the page | 4.10, 4.13, 4.14 | `dashboard/recorder_plugin.py`, `dashboard/chart.py` (new), `actors/power_manager/dashboard_plugin.py` | The approved mock, unit tests, pages drawn on a real terminal, then a test by a person |
| E10 | Medium. Real processes and hosts | Opus 5.6 | Opus 5.6, in a new session | 1, 4.11 | `daemon_supervisor/`, `documentation/` | The system test of G1 to G8 |

Haiku 5.5 does only checks with exact commands and an expected result: the
lint, the self-containment check, a search for a name, and a test run. It
reports what it finds, and decides no correction.

*When to change the model (D19).* A model stops and reports in two cases: a
test fails two times for a reason that it cannot explain, or the playbook does
not agree with the source. Sonnet 5.6 then gives the task to Opus 5.6. Opus 5.6
gives it to Fable 5.2 or to the project lead.

### 11.3 Playbooks

T0.5 wrote one playbook for each of E1 to E10, in this directory. The
[common steps](playbook_common.md) have a list of them. Each playbook has these
parts, and no design:

1. The tasks in order, each with the files that it changes
2. For each task, the name of each test and what it asserts
3. The commands that prove the task, with the expected result
4. The statements about the source to make sure of first
5. The traps for that Epic, from section 11.4
6. What is not in the Epic

### 11.4 Traps that this work found

Each of these cost time on 2026-12-28 and 2026-12-29:

- Two Actors that are not registered, with the same name, cannot be in one
  process. The second mailbox "already exists". Tests use different names.
- A `ServiceFilter` compares the complete protocol text. A filter for
  `recorder:1` does not find `recorder:0`.
- With `do_discovery()`, the add handler also runs for a secondary Registrar,
  and can run twice at a promotion. The remove handler does not run when the
  primary stops. A handler that is added late does not get the Services that
  are already registered.
- `do_request()` and `do_command()` wait with no limit unless the caller gives
  `timeout`.
- `remove_message_handler()` raises an error for a wildcard topic until T3.1.
- `mqtt.publish()` waits up to 2 s when there is no connection. Examine the
  connection state before a publish.
- `set_last_will_and_testament()` disconnects from the MQTT server, and then
  connects again.
- A value that a client writes to a shared variable arrives as text.
- A Service id can be used again in one process, after a Service is removed.
  A topic path is thus not a permanent identity.
- Python gives one logger for each name. Two Services with the same name
  share it, until E11.
- All paths in `StorageFileImpl` depend on the current directory. A command
  that uses `Storage` must not change its directory after the start.
- `Storage` prints an error, and returns nothing. Examine the result of `add`.
- The Dashboard makes each page again when the terminal changes size.
- A ProcessManager that cannot connect to the MQTT server at start exits, and
  leaves its processes.
- The MQTT server drops messages for a slow receiver, and only its own log says
  so. A test on one fast computer does not show this. Stop the receiver for 1 s
  in the test.
- `parse()` reads a first value that ends with a colon as a keyword. Do not put
  text from a person or a log first in a list.
- `do_request()` and `ListRequest` discard a reply that is not complete.
  `do_request()` also does not remove its message handler. Until T3.5, it gives
  an empty reply if `(item_count N)` is lost.
- `remove_timer_handler()` removes the first timer with an equal handler. Two
  timers that use the same method are not different. Use one function for each.
- A Service that registers again with a new Registrar gets a new `time_add`.
- On macOS, file names that differ only in upper and lower case are the same
  file.
- A comparison of two designs must do the same work in each one. The first
  measurement for D20 did not, and its result was wrong by more than 10 times.
- A test for damage can pass because the damage did not occur. Sixty kills left
  no incomplete line. Count the damage that each test made, and take the rule
  out to see the test fail.
- `respawn.sh` starts a process again after each exit, also a normal one. Thus
  `aiko_recorder exit` is then a restart.
- `generate()` loses the quotes of a text that starts with a quote, until
  T2.1.
- The top-level `.root` of `Storage` is an absolute link, by design. Until a
  person changes it, a copy of a store leads to the original, and the entries
  of a moved store lead to nothing. `initialize` does not change it.
- A comparison of an Aiko Services function with one of the Python library is
  not equal until the first one is optimized. JSON in Python is C code.

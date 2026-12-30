---
title: Recorder
description: An Actor that records the log records of all Services on disk,
  gives them to its clients, and shows the newest ones as shared state
type: concept
audience: [architects, developers, end-users]
status: work-in-progress
ste: adapted
source:
  - src/aiko_services/main/recorder.py
  - src/aiko_services/main/recorder_cli.py
  - src/aiko_services/main/record_store.py
  - src/aiko_services/main/response.py
  - src/aiko_services/main/log_model.py
related: [design_overview, service, share, registrar, dashboard, message]
version: "0.6"
last_updated: 2026-12-30
---

# Recorder

## Overview

Source code: [`src/aiko_services/main/recorder.py`](../../src/aiko_services/main/recorder.py)

The **Recorder** is an [Actor](actor.md) that keeps the log records of all
Services in a namespace. It writes them to a store on disk, so they are
available after a Service ends, and after the Recorder or its host starts
again. A client asks for them with the function `read`. The Recorder also
keeps the newest records in memory, and shows the newest one of each log topic
in its [shared state](share.md), for example on the
[Dashboard](dashboard.md).

**Why to use it**: to see what a Service logged before you looked at it, or
before it stopped, without a connection to each process:

```bash
aiko_registrar &
aiko_recorder run &
```

```bash
aiko_recorder read --since 15m --level WARNING
```

## For application developers

### Command-line usage

| Command | Function |
|---|---|
| `aiko_recorder run [OPTIONS] [TOPIC_PATH_FILTER]` | Run the Recorder |
| `aiko_recorder exit` | Stop the Recorder, after its records are stored |
| `aiko_recorder list [SOURCE ...]` | List the sources: number of records, first and last time |
| `aiko_recorder read [SOURCE ...]` | Show stored records, oldest first |
| `aiko_recorder doctor` | Examine the store and the Recorder, and change nothing |

**`run`** starts the Recorder. There is no default sub-command. `TOPIC_PATH_FILTER` is an MQTT topic filter, and defaults
to `{namespace}/+/+/+/log`, the log topic of each process in the namespace.

| Option | Function |
|---|---|
| `--store` | The store, `file:~/.aiko_services/recorder/{namespace}/` by default |
| `--no_store` | Keep records in memory only |
| `--lru_cache_size`, `-l`, and `--ring_buffer_size`, `-r` | Topics in memory, and records of each one. 128 by default |
| `--reply_limit` | Records in one reply. 4,096 by default |
| `--write_period` | Seconds between writes to the disk. 1.0 by default |
| `--storage_free` | Percent of the disk that stays free. 10 by default |

Each option but the first two is also a shared variable, so the Dashboard
changes it while the Recorder operates.

**`read`** shows the newest 10 records of all sources, and has filters:

```bash
aiko_recorder read -n 50 -f                       # the newest 50, then follow
aiko_recorder read "aiko/robbie/+/+/log"          # one host
aiko_recorder read --since 15m --grep "timeout"   # the last 15 minutes
aiko_recorder read --since 09:00 --until 09:30    # local time
aiko_recorder read -b --since 3d --level ERROR    # with no Recorder
```

- The time is local time. `--utc` shows UTC, and `--json` always has UTC.
- `list` and `read` ask the running Recorder. With `--bootstrap`, `-b`, they
  read the store of this host directly, with no Recorder and no MQTT server.
  They write nothing. No command changes to `-b` by itself.
- The exit status is 1 if no Recorder answers in the timeout, or if only a part
  of the reply arrived. That part is shown.
- A record with no level, for example a traceback, stays in the output of
  `--level`.
- `-f` through the Recorder shows new records as they arrive. It does not show
  the end of a process until the next `read`. `-b -f` does.

**`doctor`** reads each record, and examines the files, the free space and the
Recorder. Each line has `OK`, `WARNING` or `FAULT`, and each problem has
advice. The exit status is 0, 1 or 2, for a script or a monitor.

- `--quick` reads only the newest file. Use it for a large store.
- An abrupt stop stays in the store, so `doctor` shows a `WARNING` for it from
  then on.
- To repair a lost record is not possible. The Recorder makes an index or a
  summary again when it starts.

### What is stored

- *Only log topics.* A record of a topic that does not end with `/log` stays in
  memory only.
- *Exactly as it arrived.* The Recorder adds its arrival time, and changes no
  character. The time of the sender is in the text.
- *The end of a process.* A host uses a process id again, so one topic can have
  the records of two processes. A line `process ended` divides them. For
  the primary [Registrar](registrar.md), the Recorder uses `(primary absent)`,
  because that Registrar sends no `(absent)` of its own.
- *A problem with the disk does not stop the Recorder.* It continues in
  memory. `storage.state` shows `fault`, or `stopped` when there is little free
  space, and `metrics.not_stored` counts the records.
- *One Recorder for each store.* A second one does not start. To run
  one Recorder for each site is sufficient.
- *A host name with dots.* In the name of a shared variable, each dot of a
  topic is `%2E`. The topic itself does not change.

### The Dashboard page

`aiko_dashboard` has a page for each Recorder. Select the Service, then
press `S`. The page needs no `--plugin` flag, because
`ide/tui/dashboard/plugins.py` is the default module and registers it.

The page shows each recorded topic, how many records the shared state
holds for it, and the newest one. `Enter` on a topic shows those records.
The title bar carries the count of topics, records and evictions. Below
the topics are the filters, both sizes and the metrics.

The keys are `r` to record a filter, `R` to stop one, `L` for the log
level and `H` for help. Each of those functions is one the Recorder
allows in every posture, so this page has no posture to explain, which
the ProcessManager's page does.

A `lru_cache.<topic>` item is either the newest record, as a string, or
every record the ring buffer holds, as a list. The page reads both, so it
needs no change when that question is settled.

### Public API

```python
class Recorder(Actor):
    Interface.default("Recorder", "aiko_services.main.recorder.RecorderImpl")

    exit()                          # normal stop
    list(topic_response, kind, sources)
    read(topic_response, kind, sources, count, duration)
    record_start(topic_path_filter) # record these topics as well
    record_stop(topic_path_filter)  # stop, the stored records stay
```

A client adds a filter while the Recorder operates:

```bash
mosquitto_pub -t <topic_path>/in -m "(record_start aiko/+/+/+/out)"
```

- The filter is the identity of a recording, so the same one twice has no
  effect.
- Two filters can agree with one message. It is recorded one time. The Recorder
  joins filters that overlap into one wider subscription, and ignores a
  message that agrees with none of its filters.
  `metrics.messages_ignored`, compared with `metrics.messages_received`, shows
  if that subscription is too wide.
- Deny by default (P12, ADR-023): only these functions and `set_log_level` are
  allowed. `stop` is refused.

`main/response.py` has `ResponseReader`, for a client that sends `read` or
`list`. "Specification" has the messages. The other part of the interface is
the shared state. Its variables are in
[record form](../design/recorder/record_form.md), section 6. A client can
change a Parameter only. After a write to another variable, the Recorder
publishes the value in force.

## For framework developers (internals)

### Design

```
   {namespace}/+/+/+/log          {namespace}/+/+/0/state
              │ each log record              │ "(absent)": end of a process
              ▼                              ▼
   ┌─────────────────────────────────────────────────────┐
   │ RecorderImpl (Actor)                                │
   │   lru_cache:  topic ─► deque       newest, in memory│
   │   RecordStore: log/0, log/1 ...    all, on disk     │
   └───────┬───────────────────────────────┬─────────────┘
           ▼ ECProducer                    ▼ (item_count N), (response ...)
     Dashboard, ECConsumer           clients of "read" and "list"
```

- **Bounded memory.** An LRU cache of topics, with one ring buffer for each
  topic. An evicted topic loses its shared state, and its stored records stay.
- **Order of a write.** A record waits in memory until the next flush, each
  `write_period`. An abrupt stop loses these records only.
- **Start.** The ring buffers are filled from the newest 8 files, so the time
  that a start takes has a bound.
- **Signals.** `SIGTERM` and Ctrl-C are a normal stop. Their handler raises no
  exception, because a signal can arrive during a write.
- **Reports.** The Recorder records its own log, so the rate of its warnings
  about the store and about requests has a limit.
- **Corrections.** The Recorder corrects a refused value in its `ECProducer`
  handler. Consumers get the value of the client first, and then the correction
  (see [Share](share.md)).

### CRC card

| Class | Responsibilities | Collaborators |
|-------|------------------|---------------|
| `Recorder` (Interface) | Declare the functions that a client can use | `Actor` (parent Interface) |
| `RecorderImpl` | Subscribe to each filter; keep the newest records in memory; store each log record; answer `read` and `list`; show its state | `RecordStore`; `LRUCache` (utilities); `ECProducer` ([Share](share.md)); `FunctionGate`; `main/response.py` |
| `RecordStoreFileImpl` | Keep records in files, in order, with a checksum for each line | `StorageFileImpl` |
| `ResponseReader` | Read one reply, and say if it is complete | `Process` |
| `LogModel` | Merge earlier records with live ones, with no duplicates | none |

## Specification: `recorder:1`

This section is the contract of the Recorder. The functions `add`, `update` and
`redact`, and their sub-commands, are not in the source yet. The tables show
the Epic that makes each part. The design and its reasons are in the [plan](../design/recorder/recorder_mvp_plan.md). The form
of the records on disk, and each shared variable, are in
[record form](../design/recorder/record_form.md). A change to this contract
needs the project lead's approval.

**Summary.** The Recorder keeps log records on disk, and the history of other
Services, for example the Registrar. The functions `add`, `read`, `list`,
`update` and `redact` use these records.

### Requirements

| # | Requirement | Epic |
|---|---|---|
| R1 | A record that the Recorder confirmed is available after the process or the system stops abruptly | E2, E3 |
| R2 | A damaged record is never returned as correct. A reader sees where records are absent | E2 |
| R3 | An abrupt stop loses at most the log records of about one `write_period` that were not confirmed | E3 |
| R4 | Records are in the order of arrival at the Recorder. No clock changes the order | E2 |
| R5 | Storage is permanent. In the MVP, no record goes away because of its age or the number of records. After the MVP, a maximum size and an optional expiry period remove the oldest records (D38) | E2 |
| R6 | When free disk space is low, storage stops, the Recorder reports it, and recording in memory continues | E3 |
| R7 | With no store, or with a disk fault, the Recorder operates as `recorder:0` does | E3 |
| R8 | A client can repeat an `add` request. For the newest 4,096 keys of each history, and for each redacted key, that has no effect. The Recorder loads these keys at its start | E5 |
| R9 | A redacted text is not in a reply, and not in the files of the store | E6 |
| R10 | `update` and `redact` from the bus are denied, unless the Recorder runs with `--allow_change` | E6 |
| R11 | Data from the bus is never evaluated, and never becomes a file name | E2, E3 |
| R12 | Each buffer and each reply has a bound | E3 |

### Functions

| Function | Change from `recorder:0` |
|---|---|
| `add(topic_response, kind, source, records)` | New, from E5 |
| `read(topic_response, kind, sources, count, duration)` | New, from E3 |
| `list(topic_response, kind, sources)` | New, from E3 |
| `update(topic_response, kind, changes)` | New, from E6. Denied with no `--allow_change` |
| `redact(topic_response, kind, numbers)` | New, from E6. Denied with no `--allow_change` |
| `record_start(topic_path_filter)` | None |
| `record_stop(topic_path_filter)` | It stops recording, and the stored records stay |
| `exit()` | New. It ends the process, after a normal stop of the store. `aiko_recorder exit` sends `(exit)` |
| `stop()` | Refused. It is not on the allow list, because `exit` has the one name for this function |

The allow list (P12) has `set_log_level` and each function except `stop`.
`update` and `redact` are on it only with `--allow_change`.
`recorder_handler` is not on it.

### Requests

```
(add    TOPIC_RESPONSE KIND SOURCE ((KEY VALUE) ...))
(read   TOPIC_RESPONSE KIND (SOURCE ...) COUNT DURATION)
(list   TOPIC_RESPONSE KIND (SOURCE ...))
(update TOPIC_RESPONSE KIND ((NUMBER VALUE) ...))
(redact TOPIC_RESPONSE KIND (NUMBER ...))
```

| Value | Form |
|---|---|
| `TOPIC_RESPONSE` | A topic that the client makes for this request only |
| `KIND` | `log` or `history`. `add` accepts only `history` |
| `SOURCE` | For `log`, a log topic. For `history`, the protocol name of the Service that owns it, for example `registrar`. 1 to 256 characters, with no control character and no colon at the end |
| `(SOURCE ...)` | 1 to 64 sources. `(*)` is all sources. For `log`, each one can be an MQTT topic filter with `+` and `#` |
| `KEY` | The identity of the record in its source. The same limits as `SOURCE` |
| `VALUE` | One text. The Recorder does not examine it |
| `NUMBER` | The number of a record in its kind, from a reply |
| `COUNT` | The newest records that agree with the sources, 1 to 65,536, or `*` |
| `DURATION` | Seconds before now, on the clock of the Recorder, 1 or more, or `*` |

- `add` has 1 to 64 records in one request. `update` and `redact` have 1 to
  4,096.
- If `COUNT` and `DURATION` are both given, the smaller result applies.
  `reply_limit` applies after them. It is the largest number of items in one
  reply, and it includes the marks. The oldest items are omitted.

### Replies

Each reply starts with `(item_count N)`, and N messages follow. This is the
usual form that `do_request()` reads.

| Request | Each message after `(item_count N)` |
|---|---|
| `read log` | `(response (SOURCE NUMBER TIME TEXT [FLAG]) ...)` |
| `read history` | `(response (SOURCE NUMBER TIME KEY VALUE [FLAG]) ...)` |
| `list` | `(response (SOURCE COUNT FIRST_TIME LAST_TIME) ...)` |
| `add`, `update`, `redact` | One message: `(response (KIND COUNT))` |

- *Order.* Records are oldest first, in the messages and in each message.
- *Size.* A message has 1 to 64 records. It closes before a record that makes
  it larger than 65,536 characters, but it always has one record.
- *`COUNT` in the reply to `add`* is the number of records in the request. They
  are now all flushed to the disk, or were there already. The Recorder stores
  all of them or refuses the request. For `update` and `redact`, `COUNT` is the
  number of records that the request changed, or that already had this change.
- *Refused.* The reply is `(item_count 0)`, and the Recorder logs a warning
  with the reason. It refuses a kind that it does not have, and a value that is
  not correct. It also refuses when it has no store, and when the state is
  `stopped` or `fault`. An empty result of `read` or `list` is also
  `(item_count 0)`.
- *Denied.* FunctionGate denies a function that is not on the allow list. The
  Recorder logs a warning and sends no reply. Thus a client reads the shared
  variable `allow_change` before it sends `update` or `redact`.
- *`TIME`* is the arrival time in UTC. The time of the sender is in the text
  of the log record.
- *`NUMBER`* is permanent. After an abrupt stop, the Recorder does not use the
  numbers of records that were in a reply and not on the disk.
- *`FLAG`* is absent for a usual record. A reader accepts four values or more:

| `FLAG` | Meaning | `TEXT` or `VALUE` |
|---|---|---|
| `updated` | The value was changed after the record was stored | The new value |
| `redacted` | The text was redacted | `[redacted]` |
| `binary` | The payload was not text | The payload in base64 |
| `ended` | The process of `SOURCE` ended here | `process ended` |
| `abrupt` | The Recorder stopped abruptly before this place. `SOURCE` is `*` | `abrupt stop` |
| `absent` | Records are absent here. `SOURCE` is `*`, and `NUMBER` is the first absent one | How many are absent |

For `history`, `KEY` is `*` in the last two. A mark does not use one of the
records of `COUNT`.

A reply to `read`, and then a reply to `add`:

```
(item_count 1)
(response (aiko/robbie/1201/0/log 17 2026-12-29T03:15:07.123456+00:00 13:Frame rate 29)
 (aiko/robbie/1201/0/log 18 2026-12-29T03:15:08.123456+00:00 [redacted] redacted)
 (* 19 2026-12-29T03:15:09.000000+00:00 3 absent))

(item_count 1)
(response (history 64))
```

The new lines in the example are for a person. The Recorder sends none.

### Rules for a client

1. Make a new response topic for each request. Remove its handler when the
   reply is complete or the deadline passes.
2. Give each request a timeout, 5 s by default. It starts with the request, and
   includes the discovery of the Recorder. `do_request()` waits with no limit
   unless the caller gives `timeout`, so each caller gives `timeout` and
   `timeout_handler`.
3. A reply can be incomplete, because delivery is at-most-once (P1). It is
   complete only after `(item_count N)` and then N messages. If
   `(item_count N)` is lost, the reply is not complete, and it is not empty.
4. After the timeout, do what "After a timeout" says. To send a request again
   is safe, with a new response topic.
5. Discover the Recorder with the complete protocol, `recorder:1`. A filter
   for `recorder:1` does not find `recorder:0`.

### After a timeout

A client cannot know if the request or the reply was lost.

| Request | What can be true | What the client does |
|---|---|---|
| `add` | The records are stored, or not | It keeps the records as not stored, and sends them again. A key that is already stored has no effect (R8) |
| `read` from the Registrar | Some records did not arrive | It asks one more time. Then it logs a warning, and asks again each 60 s while a Recorder is known |
| `read` from the Dashboard Log page, or from `aiko_recorder read` | The same | It shows the part that arrived, and says that the reply is not complete. The command ends with status 1 |
| `list` | The same | The command shows an error, and ends with status 1 |
| `update`, `redact` | The change is made, or not | The command says that the result is not known, and ends with status 1. The person repeats the command. The same change again has no effect |

`do_request()` discards the part that arrived. Thus the Log page and
`aiko_recorder read` use the reader of `main/response.py`, which keeps that
part. E3 makes it.

### Command line

```bash
aiko_recorder run [OPTIONS] [TOPIC_PATH_FILTER]
aiko_recorder exit
aiko_recorder list   [-b] [SOURCE ...]
aiko_recorder read   [-b] [-f] [-n COUNT] [--since TIME] [SOURCE ...]
aiko_recorder add    [-b] SOURCE KEY VALUE
aiko_recorder update [-b] NUMBER VALUE
aiko_recorder redact [-b] [--yes] NUMBER ...
aiko_recorder doctor [--quick] [--json]
```

Each sub-command uses the running Recorder. Only `--bootstrap`, `-b`, uses the
store directly, and no command changes to it by itself. Section 4.16, "Command
line", of the plan has each option.

## Current limitations and roadmap

- `add`, `update` and `redact` are not in the source yet. The kind `history` has
  no records until then
- No size limit and no expiry. Storage stops at `storage_free`
- After a write error, `list` can count a record two times, because two files
  have it. `read` gives it one time
- Records that arrive while the state is `stopped` leave no mark in the store.
  Only `metrics.not_stored` shows them
- The number of filters has no maximum. With 600 filters, one `record_start`
  takes about 60 ms
- Replay, which `s_02_InterfaceComposition` says lands here
- A recording identity of its own, instead of the filter
- The shared state carries the newest record of each topic, and not the
  whole ring buffer. A depth of 128 is about 8 KB for each record
  published, to each attached consumer. Thus this waits on a design that
  sends no large message for each log record

## Related concepts

- [Design overview](design_overview.md)
- [Service](service.md) — the parent of each Actor
- [Share](share.md) — ECProducer shared state is the Recorder's output
- [Registrar](registrar.md) — must be running for the Recorder to appear
- [Dashboard](dashboard.md) — the usual way to view recorded logs
- [Message](message.md) — MQTT subscription with wildcard topic filters

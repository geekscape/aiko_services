---
title: Recorder
description: A Service that subscribes to log topics, keeps recent records in
  per-topic ring buffers and republishes them as shared state for remote
  observation on the Dashboard
type: concept
audience: [architects, developers, end-users]
status: work-in-progress
ste: adapted
source:
  - src/aiko_services/main/recorder.py
related: [design_overview, service, share, registrar, dashboard, message]
version: "0.6"
last_updated: 2026-12-29
---

# Recorder

## Overview

Source code: [`src/aiko_services/main/recorder.py`](../../src/aiko_services/main/recorder.py)

The **Recorder** is a small diagnostic [Service](service.md). It
subscribes to a wildcard MQTT topic filter, by default every process's
log topic, `{namespace}/+/+/+/log`. It keeps the most recent records in
per-topic ring buffers. An LRU cache holds those buffers, so the
Recorder retains only the most recently active topics. Each record is
also republished into the Recorder's `ECProducer` shared state (see
[Share](share.md)). Thus the recent log activity of the whole deployment
is remotely observable, for example from the [Dashboard](dashboard.md)
or any `ECConsumer`.

**Why to use it**: to watch recent log output from *every* Aiko
Services process in one place, without attaching to each process
individually:

```bash
mosquitto_sub -t '#' -v          # raw firehose, for comparison
aiko_registrar &
aiko_recorder &                  # curated: recent logs per topic,
                                 # visible as shared state
```

## For application developers

### Command-line usage

The console script is `aiko_recorder`:

```bash
aiko_recorder [--lru_cache_size N] [--ring_buffer_size N] [TOPIC_PATH_FILTER] &
```

`TOPIC_PATH_FILTER` defaults to `{namespace}/+/+/+/log` (for example
`aiko/+/+/+/log`) — the log topic of every Service process in the
namespace. Any MQTT topic filter is accepted, but only a single filter per
Recorder is supported (recording multiple different topic paths is on the
roadmap).

A typical session, following the source header:

```bash
mosquitto_sub -t '#' -v &        # observe everything (optional)
aiko_registrar &
aiko_recorder &
aiko_dashboard                   # select the recorder Service and inspect
                                 # its "lru_cache.<topic>" shared state
```

Both sizes are shared variables as well as options, so the Dashboard
changes them while the Recorder runs. The default of each one is 128,
which is what the source always intended. A smaller LRU cache evicts the
least recently used topics at once, and a smaller ring buffer keeps the
newest records. A value out of range leaves the one in force alone, and
the Recorder publishes it again and says so in its log.

The shared state carries `metrics.records`, `metrics.topics` and
`metrics.evicted`, so a client sees how much the Recorder holds and how
much it has let go.

A log record is stored and published as it arrived. The parser gives a
length prefix to a value that holds a space, a parenthesis, a quote, a
newline or a non-breaking space. It then returns that value exactly, so
the Recorder changes nothing. Before 2026-10-23 it turned each
parenthesis into a brace, which reported a log record that nobody wrote.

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

    record(topic_path_filter)       # record these topics as well
    record_stop(topic_path_filter)  # stop, and forget what it recorded
```

An Actor since 2026-10-23, which is what `s_02_InterfaceComposition`
asks for. The spike refined `Service`, so a filter could be given only
at construction. A client adds one while it runs:

```bash
mosquitto_pub -t <topic_path>/in -m "(record_start aiko/+/+/+/out)"
```

The filter is the identity of a recording, so recording one twice
changes nothing. `record_stop` is not `stop(recording_id)`, which
`s_02` asks for and which cannot be written: `stop` is the framework's
control verb and takes no argument. ADR-025 decision 1 resolved the same
clash for the Display Actor's `exit`.

Deny by default (P12, ADR-023): the Recorder accepts `record`,
`record_stop`, `set_log_level` and `stop`, and denies every other
function. `recorder_handler` is the subscription callback, which no
client calls, so it is not on the list.

The rest of the surface is its **shared state**, consumed through
`ECConsumer` or the Dashboard:

| Share item | Meaning |
|------------|---------|
| `lifecycle`, `log_level`, `source_file` | Standard Actor health items |
| `filters` | Each MQTT filter being recorded |
| `lru_cache_size`, `ring_buffer_size` | The capacities in force |
| `lru_cache.<topic>` | The newest record seen on `<topic>` |
| `metrics.records` | Log records recorded |
| `metrics.topics` | Topics held, which is the LRU cache length |
| `metrics.evicted` | Topics evicted, each one losing its records |

Service protocol: `.../recorder:0` (under `SERVICE_PROTOCOL_AIKO`).

**Wire behavior.** Inbound, the Recorder subscribes to each filter, and
accepts the four functions above on its `in` topic. Outbound, each
received payload is republished through the standard `ECProducer` update
protocol, as an update to `lru_cache.<topic>`, exactly as it arrived:

```
" "  (space)  →  " "  (Unicode U+00A0, no-break space)
"("           →  "{"
")"           →  "}"
```

Log messages with special characters are a known weakness of the parser
(`utilities/parser.py` `generate()` / `parse()`). The source suggests
Canonical S-expressions as the eventual fix — the character substitution
is the interim measure.

There is no request / response exchange, so no sequence diagram is
warranted.

## For framework developers (internals)

### Design

```
   {namespace}/+/+/+/log  (or custom filter)
              │ every matching message
              ▼
   ┌───────────────────────────────────────────┐
   │ RecorderImpl (Service)                    │
   │                                           │
   │ lru_cache: LRUCache(size 2)               │
   │   topic_a ─► deque(maxlen=2)  ring buffer │
   │   topic_b ─► deque(maxlen=2)  ring buffer │
   │                                           │
   │ ECProducer: lru_cache.<topic> = record    │
   └──────────────────┬────────────────────────┘
                      ▼
        ECConsumer / Dashboard (remote observers)
```

Key design points:

- **Bounded memory by construction**: an LRU cache of topics, each with a
  fixed-size ring buffer (`collections.deque(maxlen=...)`) — a noisy
  deployment cannot grow the Recorder without limit.
- **Observation through shared state**, not a bespoke query protocol.
  The Recorder reuses the `ECProducer` machinery, so any existing
  consumer (Dashboard, `ECConsumer`) works unchanged. The source marks
  the `lru_cache` share entry as a HACK: only the *latest* record per
  topic is exposed as shared state, while the ring buffers hold slightly
  more history locally.
- Both capacities are currently hard-coded to **2** (`_LRU_CACHE_SIZE`,
  `_RING_BUFFER_SIZE`). The `# 128` comments show the intended
  production values, so these are debugging-sized settings. On-the-fly
  configuration of both is on the roadmap.

### Implementation notes

- `recorder_handler(aiko, topic, payload_in)` looks up the ring buffer
  for `topic`, or lazily makes it. It then appends the sanitized record
  and publishes the `ECProducer` update. When the `LRUCache` evicts its
  oldest topic, the related shared-state entry is *not* yet removed. The
  To Do notes that an eviction (`popitem()`) handler must call
  `ECProducer.remove(topic)`, so that ECConsumers stay consistent.
- A source note observes that `ECConsumer._consumer_handler()`
  (`share.py`) must handle list and dict values correctly. `(add ...)`
  appears to fail where `(update ...)` works, although the Dashboard
  ends up correct.
- The standard `log_level` change handler is wired through
  `_ec_producer_change_handler()`, so the Recorder's own logging is
  remotely adjustable like any other Service.
- The source header asks why a Python MQTT client
  `subscribe("+/+/+/+/log")` (leading wildcard, no namespace) does not
  work. That is why the filter defaults to the explicit namespace prefix.

### CRC card

| Class | Responsibilities | Collaborators |
|-------|------------------|---------------|
| `Recorder` (Interface) | Declare `record_start` and `record_stop` | `Actor` (parent Interface) |
| `RecorderImpl` | Subscribe to each filter; hold an LRU cache of per-topic ring buffers; remove an evicted topic's shared state; republish the newest record of each topic | `LRUCache` (utilities); `collections.deque`; `ECProducer` ([Share](share.md)); `FunctionGate` |

## Specification: `recorder:1` (approved, not in the source yet)

This section is the contract for the next version of the Recorder. The
sections above describe the source of today, `recorder:0`. The design and its
reasons are in the [plan](../design/recorder/recorder_mvp_plan.md). The form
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
  `reply_limit` applies after them.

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
aiko_recorder [run] [OPTIONS] [TOPIC_PATH_FILTER]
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

From the source `To Do` list and inline notes:

- Replay, which `s_02_InterfaceComposition` says lands here
- A recording identity of its own, instead of the filter
- The shared state carries the newest record of each topic, and not the
  whole ring buffer. A depth of 128 is about 8 KB for each record
  published, to each attached consumer. Thus this waits on a design that
  sends no large message for each log record
- LRU eviction does not remove the evicted topic's shared-state entry
  (needs a `popitem()` handler plus `ECProducer.remove(topic)`)
- Statistics: LRU cache length, total and per-second message rates
- Parser robustness for log payloads with special characters — the
  space / parenthesis substitution is an interim HACK. Canonical
  S-expressions are the suggested fix
- No remote method API yet — the Interface is an empty placeholder

## Related concepts

- [Design overview](design_overview.md)
- [Service](service.md) — the Recorder is a plain Service
- [Share](share.md) — ECProducer shared state is the Recorder's output
- [Registrar](registrar.md) — must be running for the Recorder to appear
- [Dashboard](dashboard.md) — the usual way to view recorded logs
- [Message](message.md) — MQTT subscription with wildcard topic filters

---
title: Registrar
description: The Service discovery hub — maintains the live directory of all
  Services, streams add / remove updates, answers share and history queries,
  and elects a primary through a bootstrap topic
type: concept
audience: [architects, developers, end-users]
status: work-in-progress
ste: adapted
source:
  - src/aiko_services/main/registrar.py
related: [design_overview, process, service, discovery, share, connection,
  state, event, message, transport, dashboard, lifecycle]
version: "0.6"
last_updated: 2026-12-30
---

# Registrar

## Overview

Source code: [`src/aiko_services/main/registrar.py`](../../src/aiko_services/main/registrar.py)

The **Registrar** is the discovery hub of an Aiko Services deployment. It
is a [Service](service.md) that maintains the live directory of every
other Service. That directory holds each Service's topic path, name,
protocol, transport, owner and tags. The Registrar streams filtered
updates to anyone who asks. Every process finds the
primary Registrar through a single retained MQTT bootstrap topic, registers
its Services there, and learns about all other Services from it. All
higher-level [discovery](discovery.md) — `do_command()`, `do_request()`,
the `ServicesCache`, the [Dashboard](dashboard.md) — is built on the
Registrar's wire protocol.

A deployment runs exactly one *primary* Registrar per namespace. Additional
Registrars become *secondaries* and promote themselves if the primary
disappears (work-in-progress — see the roadmap).

**Why to use it**: nothing else works without it — it is the first thing
started in every Aiko Services system:

```bash
aiko_registrar run &
aiko_dashboard        # everything the Dashboard shows comes via the Registrar
```

## For application developers

### Command-line usage

The console script is `aiko_registrar` (defined in `pyproject.toml`). The
module fallback is `src/aiko_services/main/registrar.py`:

```bash
aiko_registrar run      # run a Registrar Service (foreground)
aiko_registrar run &    # ... or in the background
```

There is no default sub-command. Before 2026-12-30, `aiko_registrar` alone also
ran the Registrar.

There are no options yet — `--primary` (force take-over of the primary
role), `show [registrar_filter]` and `kill service_filter` appear in the
source To Do list but are **not implemented**.

Because the wire protocol is plain S-expressions over MQTT, `mosquitto_pub`
/ `mosquitto_sub` work as a diagnostic CLI (from the source header, where
`TOPIC_PATH=$NAMESPACE/$HOST/$PID/$SID` is the Registrar's own topic path):

```bash
mosquitto_pub -t $TOPIC_PATH/in -m  \
    "(add topic_prefix name protocol transport owner $TAGS)"
mosquitto_pub -t $TOPIC_PATH/in -m "(remove topic_prefix)"
mosquitto_pub -t $TOPIC_PATH/in -m "(share response * * * * $TAGS)"
```

Observing the whole conversation is the single most useful Aiko Services
debugging technique:

```bash
mosquitto_sub -t '#' -v
```

### Public API

```python
class Registrar(Service):
    Interface.default("Registrar", "aiko_services.main.registrar.RegistrarImpl")
```

The Registrar Interface currently declares no Python methods. To define
the public API on the Interface is the first item on the source To Do
list. The public contract *is* the wire protocol (currently version 2,
`REGISTRAR_VERSION`). Application code usually reaches that protocol
through `do_discovery()`, `do_command()`, `do_request()` and the
`ServicesCache`, and not directly (refer to [Discovery](discovery.md) and
[Share](share.md)).

**Bootstrap topic.** The primary announces itself on the retained topic
`{namespace}/service/registrar` (`aiko.TOPIC_REGISTRAR_BOOT`):

```
(primary found TOPIC_PATH VERSION TIME_STARTED)   # retained
(primary absent)                                  # retained; also the LWT
```

`(primary absent)` is also installed as the primary's MQTT Last Will and
Testament, so a crashed Registrar is announced automatically by the MQTT
server. Every process subscribes to this topic at start-up. "found" moves
its [Connection](connection.md) state to `REGISTRAR` and triggers
registration of all its Services.

**Topics the Registrar subscribes to:**

```
{namespace}/service/registrar   (primary found ...) | (primary absent)
{registrar topic_path}/in       (add ...) (remove ...) (share ...) (history ...)
{namespace}/+/+/+/state         (absent)      ← Service/Process LWT death notices
```

**Registration** (published by `aiko.process` for every Service that has a
protocol):

```
(add TOPIC_PATH NAME PROTOCOL TRANSPORT OWNER (TAG ...))
(remove TOPIC_PATH)
```

Every accepted `add` / `remove` is re-broadcast unchanged on the
Registrar's `topic_out`. Subscribe to `{registrar topic_path}/out` to
keep a cache current without polling.

**Queries.** `share` returns the current directory filtered by
ServiceFilter fields (`*` matches anything). `history` returns recently
*removed* Services (count `*` means the default limit, 16):

```
(share   RESPONSE_TOPIC NAME PROTOCOL TRANSPORT OWNER TAGS)
(history RESPONSE_TOPIC COUNT|*)
```

Responses use the standard item-count grammar on `RESPONSE_TOPIC`:

```
(item_count N)
(add TOPIC_PATH NAME PROTOCOL TRANSPORT OWNER (TAG ...))              × N
      # a history record appends two fields: TIME_ADD TIME_REMOVE
```

A `history` record appends the Registrar's own record of when the Service
arrived and left. Both are `time.monotonic()` floats, which order events
within one Registrar process and mean nothing outside it, so a reader
cannot show them as a time. A reader therefore accepts six fields or
more, never exactly six.

After a `share` response, the Registrar publishes `(sync RESPONSE_TOPIC)`
on its `topic_out`. A `ServicesCache` uses that marker to know two facts:
its initial snapshot is complete, and the live `add` / `remove` stream is
now authoritative.

**Sequence** — a Service starts, registers and is discovered:

```
 Process (new Service)         MQTT retained topic          Registrar
      │                              │                          │
      │◄─(primary found T V TS)──────│      (published at primary
      │  Connection → REGISTRAR      │       promotion, retained)
      │                              │                          │
      │──(add TOPIC NAME PROTO ...)──────────────────────────► /in
      │                              │      store; service_count++
      │◄─────────────────────(add TOPIC NAME PROTO ...)─────── /out
      │                              │                          │
   Discovering client               │                          │
      │──(share MY_TOPIC * * * * *)──────────────────────────► /in
      │◄─(item_count N)──────────────────────────── to MY_TOPIC │
      │◄─(add ...) × N ───────────────────────────── to MY_TOPIC│
      │◄─(sync MY_TOPIC)────────────────────────────────────── /out
      │  then track live (add ...) / (remove ...) on /out       │
```

**Death notices.** When a process dies, its MQTT LWT publishes `(absent)`
on `{topic_path}/state` (see [State](state.md)). The Registrar removes the
Service, stamps `time_remove`, pushes the record onto its history ring
buffer (4096 entries) and broadcasts `(remove TOPIC_PATH)`. A state topic
with service id `0` means the whole *process* terminated, and all of that
process's Services are removed together.

**Shared state** (visible on the Dashboard through `ECProducer`): `aiko_id`,
`lifecycle` (the election state: `start` → `primary_search` →
`primary_probe` → `secondary` | `primary`), `log_level`, `source_file`,
`service_count`.

## For framework developers (internals)

### Design

```
              ┌────────────────────────────────────────────┐
              │ RegistrarImpl (Service)                    │
              │                                            │
   /in ──────►│ _topic_in_handler: add/remove/share/history│
   /probe ───►│ _probe_handler: (item_count 0) → alive     │
   +/+/+/state│ _service_state_handler: (absent) → remove  │
   boot topic►│ _registrar_handler: found/absent           │
              │                                            │
              │ services: Services()   (live directory,    │
              │   nested dict: process → service → details)│
              │ history: deque(maxlen=4096) (removed)      │
              │                                            │
              │ StateMachine:                              │
              │  start ─initialize─► primary_search        │
              │   primary_search ─primary_found─►          │
              │                        primary_probe       │
              │   primary_probe ─primary_alive─► secondary │
              │   primary_probe ─primary_dead|absent─►     │
              │                        primary_search      │
              │   primary_search ─primary_promotion─►      │
              │                              primary       │
              │   primary|secondary ─primary_failed─►      │
              │                              primary_search│
              └────────────────────────────────────────────┘
```

Key design points:

- The Registrar is a plain **Service**, not an Actor. Commands arrive as
  raw payloads on `topic_in`, which `_topic_in_handler()` handles. They
  do not arrive as remote method calls. Whether it must become an Actor,
  and indeed a sub-class of [Category](category.md), is an open To Do.
- **Election by retained message**: on `initialize` the state machine
  enters `primary_search` and starts a 2-second timer
  (`_PRIMARY_SEARCH_TIMEOUT`). If the bootstrap topic delivers
  `(primary found ...)` first, this Registrar probes the announced
  primary (see the next item). If not, the timer fires
  `primary_promotion`.
- **A found primary is probed before this Registrar yields.** A retained
  announcement can outlive its Registrar: when the MQTT server and the
  Registrar stop together (a power cycle), the server keeps the retained
  message, but it never sends the will. So in `primary_probe` the
  Registrar sends `(history TOPIC_PATH/probe 0)` to the primary's
  `topic_in`. That request has exactly one reply, `(item_count 0)`. A
  reply makes this Registrar a *secondary*. No reply in 3 s
  (`_PRIMARY_PROBE_TIMEOUT`, plus up to 0.5 s of jitter) means that the
  announcement is stale. The Registrar logs a WARNING, publishes the
  retained `(primary absent)` that the dead primary never sent, and
  returns to `primary_search`. The echo of that `absent` then promotes
  it, or the search timer does, when the echo is lost.
- **Special cases of the probe.** An announcement of this Registrar's
  own topic path, from before it was ever primary, is stale (a process
  id used again after a reboot): the Registrar publishes `absent`
  without a probe. A newer announcement during a probe is probed
  instead. An `absent` during a probe returns the Registrar to
  `primary_search`, and it publishes nothing. On promotion the new
  primary clears the retained topic, installs the `(primary absent)` LWT,
  then publishes the retained `(primary found ...)` announcement. If the
  primary fails (`(primary absent)` observed), survivors drop their
  directory and re-enter `primary_search`.
- **State lives in one place**: the primary's in-memory `Services`
  directory plus the history ring buffer. Secondaries currently hold
  nothing (acquiring the primary's state is on the roadmap). Clients keep
  eventually-consistent copies through `ServicesCache`.
- The directory is ordered so that the Registrar's own entry sorts first
  (`Services.add_service()` special-cases `REGISTRAR_PROTOCOL`), which
  keeps the Registrar at the top of Dashboard listings.

### Implementation notes

- `StateMachineModel` drives `StateMachineOld` (refer to
  [State](state.md)). Each `on_enter_*` callback updates the shared
  `lifecycle` value, so the election is observable remotely.
- `on_enter_primary()` wraps LWT installation in `try/except SystemError`
  — if the MQTT server is unavailable the transition rolls back through
  `primary_failed`.
- The model keeps a set of the timers that are pending, and each
  `on_exit_*` callback removes its own timer. This matters because
  `event.remove_timer_handler()` decreases the handler count even when it
  removes nothing.
- `_service_add()` ignores duplicate `add`s for a known `topic_path`, and
  re-publishes the *original inbound payload* on `topic_out` rather than
  regenerating it.
- `time_add`, `time_remove` and the boot announcement's `TIME_STARTED`
  are `time.monotonic()`: they order events within one process and mean
  nothing outside it. Giving the Registrar a wall-clock record of each
  Service is deferred work, and `s_03_SelfAwarenessTelemetry` REQ-9 sets
  the convention it will use.
- The boot announcement has always carried the Registrar's version, and
  no client read it. A client now reports a mismatch, because the symptom
  of one is a Registrar that appears to register nothing.
- The client-side counterparts live elsewhere and are worth reading
  together with this file: `process.py` (`on_registrar()`,
  `_add_service_to_registrar()`) and `share.py` (`ServicesCache`
  history → share → loaded → ready start-up sequence).

### CRC card

| Class | Responsibilities | Collaborators |
|-------|------------------|---------------|
| `Registrar` (Interface) | Declare the Registrar Service type (no Python methods yet — the contract is the wire protocol) | `Service` (parent Interface) |
| `RegistrarImpl` | Maintain the `Services` directory and removal history; handle `add` / `remove` / `share` / `history`; re-broadcast changes on `topic_out`; watch `+/+/+/state` for deaths; run the primary election | `Services` / `ServiceTopicPath` ([Service](service.md)); `ECProducer` ([Share](share.md)); `StateMachineOld` ([State](state.md)); `event` timers ([Event](event.md)); `aiko.message` ([Message](message.md)) |
| `StateMachineModel` | Define states / transitions; probe a found primary and publish `(primary absent)` when it does not reply; on promotion publish the retained announcement and install the `(primary absent)` LWT | `StateMachineOld`, `ECProducer`, `aiko.message`, `event` timers |

## Specification: `registrar:3` (approved, not in the source yet)

This section is the contract for the next version of the Registrar. The
sections above describe the source of today, `registrar:2`. The design and its
reasons are in section 4.3, "Registrar history", of the
[plan](../design/recorder/recorder_mvp_plan.md). A change to this contract
needs the project lead's approval.

**Summary.** The Registrar stores each removed Service in the
[Recorder](recorder.md), and gets its earlier history from the Recorder when it
becomes the primary. The times in the history are UTC. One Registrar is the
primary, also after two of them promote themselves.

### Requirements

| # | Requirement | Epic |
|---|---|---|
| R1 | After the Registrar is killed and started again, `aiko_registrar list --history` shows the Services that stopped before | E5 |
| R2 | A removal is in the store within `removal_time`, if a Recorder operates | E5 |
| R3 | A removal that is not stored is sent again: with the next removal, when a Recorder is discovered, and at least each 60 s while a Recorder is known | E5 |
| R4 | With no Recorder, the Registrar operates as `registrar:2` does. It never waits for a Recorder before it answers | E5 |
| R5 | The history has no duplicates, in the Registrar and in each `ServicesCache` | E5 |
| R6 | When more than one Registrar is the primary, all but the last one announced become secondaries | E4 |
| R7 | Only the current primary stores and restores history | E5 |
| R8 | Each `ServicesCache` follows the last primary announced, with or without `(primary absent)` | E4 |
| R9 | A lost history message does not hide the running Services from a client | E5 |

### Messages

| Message | Change from `registrar:2` |
|---|---|
| `(add ...)`, `(remove ...)`, `(share ...)` | None |
| `(history TOPIC_RESPONSE COUNT)` | None |
| Reply to `history`: `(add TOPIC_PATH NAME PROTOCOL TRANSPORT OWNER (TAG ...) TIME_ADD TIME_REMOVE)` | The two times are UTC, and not monotonic numbers. Each message comes from `generate()` |
| `(sync history)` on `/out` | New. The history changed after a `read`. A client that uses history asks for it again. `registrar:2` clients ignore it |
| `(primary found TOPIC_PATH VERSION TIME_STARTED)` | `VERSION` is 3 |

```
(add aiko/robbie/1201/1 camera github.com/geekscape/aiko_services/protocol/actor:0 mqtt pi (ec=true) 2026-12-29T01:00:00.000000+00:00 2026-12-29T03:15:07.100000+00:00)
```

- *`TIME_ADD`* is when this Registrar first knew the Service. After a Registrar
  starts again, that is later than the start of the Service.
- *`TIME_REMOVE`* is when the Registrar removed the Service.
- *Syntax and meaning.* The number of fields is the same. The meaning of two
  fields changes, so the version increases. A new `ServicesCache` reads
  `registrar:2` too, and shows its times as not known.

### Records in the Recorder

The Registrar uses `add` and `read` with the kind `history`
and the source `registrar` (see the [Recorder](recorder.md) specification).

| Value | Form |
|---|---|
| `KEY` | `TOPIC_PATH@TIME_ADD`. No code reads the parts of a key |
| `VALUE` | The complete `(add ...)` message of the `history` reply, as one text |

```
(add aiko/robbie/1100/1/add/7 history registrar ((aiko/robbie/1201/1@2026-12-29T01:00:00.000000+00:00 167:(add aiko/robbie/1201/1 camera github.com/geekscape/aiko_services/protocol/actor:0 mqtt pi (ec=true) 2026-12-29T01:00:00.000000+00:00 2026-12-29T03:15:07.100000+00:00))))
(read aiko/robbie/1100/1/read/8 history (registrar) 256 *)
```

- *Merge.* The union by `KEY`. A stored record never changes, so repeated, late
  and out-of-order replies have no effect.
- *Stored.* A record is stored when `COUNT` in the reply is the number that was
  sent. If not, all the records of that request wait.
- *A record that does not parse,* is redacted, or has a different number of
  fields is ignored, and counted in the log.
- *Timeout.* Each request has one. For `add` it is a half of `removal_time`,
  and for `read` it is 5 s. A reply that is not complete is the same as no
  reply. After two `read` requests with no complete reply, the Registrar
  logs a warning, and asks again each 60 s while a Recorder is known.
  `history.state` stays `restoring`.
- *Bound.* 4,096 records in memory, the newest by `TIME_REMOVE`.

### Election

One transition is new, `primary` to `secondary`:

1. A primary that hears a different Registrar announced starts a timer of 1 s.
2. When the timer ends, it reads the last announcement. If that names a
   different Registrar, this one becomes a secondary.
3. It cancels its requests to the Recorder, and keeps its history in memory. It
   clears its directory of Services, and records no removal while it is a
   secondary. If not, one Service can be in the history two times.
4. It replaces its `(primary absent)` will with the usual will of a process.
   If not, its later stop removes the correct primary. To change the will, it
   connects to the MQTT server again.

All Registrars get the announcements in the same order from one MQTT server.
They thus agree on the last one, and no clock is necessary (P4).

### Command line

| Option | Use |
|---|---|
| `aiko_registrar run --removal_time SECONDS` | 1 to 300, 5 by default |
| `aiko_registrar run --restore_count COUNT` | 1 to 65,536 or `*`, 256 by default |
| `aiko_registrar run --restore_duration SECONDS` | 1 or more, or `*`, which is the default |
| `aiko_registrar list --history` | Shows both times, in local time |
| `aiko_registrar list --history --utc` | Shows both times as they are stored |

The three `run` options are also shared variables. Section 6.2, "Registrar", of
the [record form](../design/recorder/record_form.md) has each variable.

## Current limitations and roadmap

From the source `To Do` list — highlights (the source marks several as
**BUG**):

- **Fixed (2026-10-01, #109)**: a stale retained `(primary found ...)` on the
  bootstrap topic (for example, after a system crash where no LWT fired)
  prevented a new Registrar from ever becoming primary. The liveness
  probe replaces it within about 5 s. The integration test
  `tests/integration/test_registrar_election.py` needs an MQTT server,
  so it skips in CI until CI has one
- **BUG**: with multiple secondaries, when the primary fails *all*
  secondaries promote themselves to primary
- **BUG** (noted at `_service_remove()`): process-level removal of all of
  a process's Services needs review. Also `service_count` should be
  coerced with `int()` when updated through ECProducer
- `--primary` (forced take-over), `show`, `kill` CLI commands are
  planned, not implemented
- Secondaries should acquire the primary's history / directory, announce
  themselves on the bootstrap topic, and the Dashboard should surface
  primary / secondary health
- Define the public API as methods on the Registrar Interface. Consider
  Registrar as an Actor and as a sub-class of Category. Reimplement
  ServicesCache using ECProducer / ECConsumer
- Proper protocol matching (interface-style, with inheritance) instead of
  exact string comparison. Allow Services to update their details (for example
  tags) on the fly
- A primary does not announce itself again after an MQTT server restart
  without persistence, where the retained announcement is lost.
- Robustness: handle MQTT server restart or migration to another host.
  Add real consensus (the source cites Raft and CRDTs) for
  primary / secondary replication

## Related concepts

- [Design overview](design_overview.md)
- [Process](process.md) — does the boot handshake and (re)registers its
  hosted Services
- [Service](service.md) — what is registered. `Services`, topic paths, tags
- [Discovery](discovery.md) — `do_discovery()` and its related functions
  build on the Registrar
- [Share](share.md) — `ServicesCache` consumes the share / history protocol
- [Connection](connection.md) — the `REGISTRAR` connection state
- [State](state.md) — the election state machine. `(absent)` death notices
- [Message](message.md) / [Transport](transport.md) — MQTT, retained
  messages and Last Will and Testament
- [Dashboard](dashboard.md) — the human view of the Registrar's directory
- [LifeCycle](lifecycle.md) — relies on Registrar liveness notifications

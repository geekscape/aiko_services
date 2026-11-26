---
title: StoreForward — pluggable transports, implementation plan (Phase X)
description: The phases X0 to X13 that implement the pluggable transports
  design. Phases X1 to X5 are the MVP, the MQTT transport at parity with
  the HTTP transport. Phase X pauses after the MVP gate and continues later
type: plan
audience: [project-lead, architects, developers, ai-coding-agents]
status: proposal
ste: adapted
related: [store_forward_transports_design, ../../concepts/store_forward,
  ../../../constitution/e_06_TestingStrategy,
  ../../../constitution/adr/ReadMe]
last_updated: 2026-11-26
---

# StoreForward — pluggable transports, implementation plan (Phase X)

**Status:** proposal, 2026-11-26. It waits for the review and approval of the technical lead.
The design is in [store_forward_transports_design.md](store_forward_transports_design.md).
Section numbers below, such as "design 4.4", refer to that document.

## 1. Summary

The work is Phase X, in steps X0 to X13. X0 is the design and this plan. X1 to X5 are the
**MVP**: the MQTT transport at parity with the HTTP transport, with a link Connection that
survives failure and tests that inject faults. After the MVP gate, Phase X pauses, so that an
application can deploy on the MQTT transport. X6 to X13 continue later and complete the
design.

```
 X0 design ──► X1 protocol ──► X2 link Connection ──► X3 MQTT transport ──┐
                    │                                                      ▼
                    └──► X4 conformance and chaos ◄────────────────────────┤
                                     │                 X5 telemetry, plug-in
                                     ▼
                              ══ MVP gate ══   Phase X pauses here
                                     │
      X6 Connection corrections ─► X7 many Connections, AIKO_MQTT_URL ─► X8 TLS
      X9 store policy ─► X10 order and schedule ─► X11 envelope, compression
      X12 function calls ─► X13 chaos gate 2, diagrams from the code
```

## 2. Rules for all phases

- Each phase is one branch and one pull request in this repository. The technical lead pushes,
  reviews and merges.
- Each phase ends with its tests green on Linux and macOS, flake8 clean, and the documents it
  names updated in the same pull request.
- No phase changes the reader and writer elements or the segment format.
- A test that uses an MQTT server on a shared host uses the namespace `aikotest`.
- An ADR is written and accepted before the code that depends on it. Section 5 is the register.
- No document claims more robustness than the last gate showed.

## 3. The MVP: X0 to X5

### X0. Design and plan

| # | Task | Result |
|---|------|--------|
| X0.1 | The three diagrams of the current design | `diagrams/store-forward-current-*` |
| X0.2 | The design document | `store_forward_transports_design.md` |
| X0.3 | The three diagrams of the next design | `diagrams/store-forward-next-*` |
| X0.4 | This plan | `store_forward_transports_plan.md` |
| X0.5 | Review and approval by the technical lead, with answers to the open questions Q1 to Q8 | **Pause here** |

### X1. The link protocol, written down

| # | Task | Result |
|---|------|--------|
| X1.1 | ADR-A (the link protocol) and ADR-B (bulk data over MQTT for StoreForward), with the one-sentence addition to P13 | Two accepted ADRs |
| X1.2 | Move the code that is the same for every transport out of `store_forward_http.py`: the part and `.meta` handling, the sha256 check, the move to the inbox, the receiver offset rule | A module `store_forward_link.py`, with no behavior change. The HTTP tests stay green with no edit |
| X1.3 | The chunk frame, the window and the seven messages as pure functions with unit tests | Design 4.2 and 4.4 in code |
| X1.4 | A compatibility test set: the HTTP tests of today, and a video application of today, run with no edit after each later phase | Design 2 |

**Leaves the phase when:** all tests of today pass, and X1.2 changed no test.

### X2. The link Connection

| # | Task | Result |
|---|------|--------|
| X2.1 | The URL parser for `mqtt`, `mqtts`, `ws`, `wss`, with the query options | Design 9.4, unit tests |
| X2.2 | `LinkConnectionMQTT`: QoS 1, persistent session, stable client identifier, publish confirmation by message identifier, no waits, bounded queues | Design 9.2 |
| X2.3 | Reconnect with back-off and jitter, the address resolved before each connect, dead-link detection, a refused connection as a state | Design 9.2 |
| X2.4 | Confirmed subscriptions, made again at each connect | Design 9.2 |
| X2.5 | TLS options in the parser and one test against a local MQTT server with TLS | Design 9.5 |
| X2.6 | Tests for each fault C1 to C10 and C13 to C14 of design 9.1, against the link Connection | One test for each fault, that fails against the Connection of today where the two can be compared |

**Leaves the phase when:** the link Connection passes its fault tests with the MQTT server
restarted, refused and unreachable.

### X3. The MQTT transport

| # | Task | Result |
|---|------|--------|
| X3.1 | `store_forward_mqtt.py`, an implementation of `StoreForwardMessage` on `LinkConnectionMQTT` | Design 4.4 |
| X3.2 | Send: offer, accept, chunks in a window, progress, complete, verified | Segments from each end |
| X3.3 | Receive: the offset rule, duplicates discarded, a gap answered with `progress` | Resume after any loss |
| X3.4 | Commands, cancel, and the link state from presence and the last will | The same events as HTTP |
| X3.5 | `aiko_store_forward` takes `--link_url`, `--link_id` and `--end`. The scheme of the URL selects the transport. The `server` and `edge` commands of today stay | One console script for both transports |

**Leaves the phase when:** a file put in the outbox of one end arrives in the inbox of the
other. This is true in both directions, with an MQTT server restart during the transfer.

### X4. Conformance and chaos, gate 1

| # | Task | Result |
|---|------|--------|
| X4.1 | The conformance suite, with the transport as a parameter. Each case runs with text, video (MP4) and random bytes. Both transports must pass all of it | Design 4.5 and 10.1 |
| X4.2 | The test harness for processes, moved into this repository in a generic form | Start, kill, stop, continue, logs |
| X4.3 | The network monkey: a TCP proxy in Python | Design 10.2 |
| X4.4 | The process monkey and the MQTT monkey | Design 10.2 |
| X4.5 | The invariant checker and the random seed record | Design 10.3 |
| X4.6 | The MQTT runs use arrangement A of design 4.4 (one MQTT server for both senders, the edge end outbound only) and arrangement B. A chaos run of one hour on each transport. Each defect found gets a test and a correction | Gate 1 of design 10.4 |
| X4.7 | A chaos section in `constitution/e_06_TestingStrategy.md` | Section 5 |

**Leaves the phase when:** gate 1 passes on both transports, twice in a row, with different
seeds.

### X5. Telemetry, logs and the plug-in, basic

| # | Task | Result |
|---|------|--------|
| X5.1 | The share items marked "yes" in design 11 | Share and unit tests |
| X5.2 | `--log_file` with rotation, and one INFO record for each state change with its cause | A failure can be read after the event |
| X5.3 | The status file and `aiko_store_forward status` | Works with no MQTT server |
| X5.4 | The basic Dashboard plug-in page | Design 11 |
| X5.5 | `concepts/store_forward.md` updated: transports, the link protocol, limitations, roadmap | Documentation |

**Leaves the phase when:** an operator can say why a link is down, for each chaos fault of
X4. The page, the status command or the log file gives the answer.

### The MVP gate

All of these are true:

1. X1 to X5 are merged.
2. Gate 1 of design 10.4 passes on both transports.
3. The six diagrams agree with the code.
4. The documents say which failures the tests cover, and claim no more.
5. A video application of today works with no change on both transports (design 2).

**Phase X pauses here.** An application that waits for the MQTT transport can now pin this
commit and continue its own build and deployment phases.

## 4. After the MVP: X6 to X13

The order can change when Phase X starts again. Each phase starts with its ADR where the
register names one.

| Phase | Content | Design | ADR |
|-------|---------|--------|-----|
| X6 | Corrections to the Connection of the process (`main/message/mqtt.py`), one fault at a time from C1 to C15, each with the test from X2.6 | 9.1, 9.3 | ADR-C |
| X7 | Named Connections, local and remote classes, `AIKO_MQTT_URL` and `AIKO_MQTT_URL_<NAME>` in the framework. `LinkConnectionMQTT` becomes the remote class. The move to `paho-mqtt` 2 if the lead agrees (Q7) | 9.3, 9.4 | ADR-C |
| X8 | MQTTS and HTTPS in operation: client certificates, a test matrix, an operator guide | 9.5 | — |
| X9 | Store policy: custody modes, `queue_size`, `queue_bytes`, `queue_age`, the overflow policies, `queue_size = 0`, the size bounds for `sent/` and `done/` | 6.1, 6.2 | ADR-D |
| X10 | Order policy (class, then `time`, `fifo`, `lifo`, `size`) and schedules (`window`, `rate`, `not_before`), with the state `held` | 6.3, 6.4 | ADR-D |
| X11 | Envelope version 1: `media_type`, `encoding`, `expires_utc`. Compression in the transport. `capabilities()` in the SPI. The seam composed as an Interface | 5, 6.5, 7.1, 7.2 | ADR-A amendment |
| X12 | Function calls in both directions: `send_call`, the allow-list, idempotency, `invoke_at`, attachments. Parameter changes and software updates as uses | 7.3, 7.4 | ADR-E |
| X13 | Chaos gate 2: arrangement C of design 4.4 (two MQTT servers joined by a bridge), all monkeys, 24 hours, a real WAN link, Linux, macOS and Windows. The full plug-in page. Share state carried to a remote Dashboard. The six diagrams made again from the code | 10.4, 11 | — |

Later than Phase X, and not planned here:

- Persistent state for offers and the command cursor.
- Discovery of the peer by name, protocol and tags (P5).
- A ZMQ transport, and signed segments.
- One center Actor for many links.
- Complex data structures.
- Remote Streams over StoreForward (DA-6).

## 5. Constitution and ADR register

Design 14 holds the full table. This is the order of the work.

| When | Item | State on 2026-11-26 |
|------|------|---------------------|
| Before X1 | ADR-029 and P13 merged | Committed on `ai_/edge-links-store-forward-principle`, not merged |
| X1 | ADR-A, the link protocol | To write |
| X1 | ADR-B, bulk data over MQTT for StoreForward. Amends `concepts/store_forward.md` and the draft of CP-F | To write |
| X1 | One sentence added to P13: a remote MQTT server is permitted as a StoreForward transport | To write, with ADR-B |
| X1 | DA-4 and DA-6: this work recorded as evidence | To record |
| X4 | `e_06_TestingStrategy.md`: chaos tests and invariants | To write |
| X5 | `s_03_SelfAwarenessTelemetry.md`: names of the new share items checked against it | To check |
| X6, X7 | ADR-C, named MQTT Connections and `AIKO_MQTT_URL` | To write |
| X9, X10 | ADR-D, store custody and queue policy | To write |
| X12 | ADR-E, function calls over StoreForward | To write |
| Each change | An entry in `constitution/log.md`, and the ADR registry row in the same change that makes the file | Continuous |

Each ADR takes its number from `constitution/adr/ReadMe.md` when it is written. Each pull
request description lists the constitution files that it changes.

## 6. Risks

| Risk | Effect | Answer |
|------|--------|--------|
| The MQTT server of a deployment has a small payload limit, or a small limit on queued messages for each client | Chunks are refused, or a session is closed | The chunk size and the window are parameters. X2.6 tests a refused payload. The first task of a deployment is to read the limits of its MQTT server |
| A shared MQTT server carries other traffic | Large transfers delay it | The window bounds what is in flight. `rate` comes in X10. Until then, the chunk size and the window are the control |
| The session store of the MQTT server is lost | Subscriptions and queued messages are lost | The protocol does not depend on them (design 4.4). X4.4 tests it |
| `paho-mqtt` below 2.0 has limits | Some of design 9.2 is hard to do | X2 finds them early. Q7 decides the move |
| X1.2 changes HTTP behavior | The transport of today gets worse | X1.2 leaves only when no test changed |
| The MVP is taken for the whole design | A claim of robustness that the tests do not support | The MVP gate, item 4. P13 forbids the claim |

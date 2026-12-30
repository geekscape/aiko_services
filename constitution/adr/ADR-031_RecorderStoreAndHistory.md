---
title: "ADR-031 — The Recorder keeps records on disk, and the Registrar restores its history from it"
description: The Recorder gets a permanent store of log records and of the
  history of other Services, as one sequence of checked lines for each kind.
  The Registrar stores and restores its history there, with UTC times, and a
  primary that is no longer announced becomes a secondary
type: adr
audience: [project-lead, architects, developers, ai-coding-agents]
status: proposal
ste: adapted
related: [ReadMe, ADR-002_SExpressionWireEncoding, ADR-023_GuardedEvalDefaultDeny,
  ADR-029_UnreliableLinksStoreForward, ../p_00_DesignPrinciples,
  ../s_02_InterfaceComposition, ../../documentation/concepts/recorder,
  ../../documentation/concepts/registrar,
  ../../documentation/design/recorder/recorder_mvp_plan,
  ../../documentation/design/recorder/record_form]
last_updated: 2026-12-30
---

# ADR-031 — The Recorder keeps records on disk, and the Registrar restores its history from it

**Proposal, 2026-12-29.** The project lead made decisions D1 to D28 and approved the plan that
has them on 2026-12-28 and 2026-12-29. This record waits for its own acceptance (G2). The
number is claimed in this change. No source code implements it yet. *(Amended 2026-12-30:
decision 2 has five functions, in place of one function `record` (D34), with the names `add` and
`read` (D35). Decision 3 has limits after the MVP (D38).)*

## Context

The Recorder keeps its log records in memory only. When it stops, they are gone. The Registrar
keeps the Services that stopped, also in memory only, with times from `time.monotonic()`. These
times have no meaning in a different process, so a new Registrar cannot use them. Thus, after a
restart, nobody can see which Services operated before, or what they logged.

Tests on 2026-12-29 with a real MQTT server also showed a defect in the election. When a primary
stopped while two secondaries waited, both became the primary, and both stayed the primary.

## Decision

1. **One Service keeps the records.** The Recorder stores log records, and the history of other
   Services. A Service that has a history stores it in the Recorder and restores it from there.
   The Registrar is the first one (D5).
2. **Five functions** use the records: `add`, `read`, `list`, `update` and `redact` (D34, D35).
   The kind of record is an argument, so a new kind needs no new function. Replies use
   `(item_count N)` (D5, D6).
3. **Storage is permanent, with limits after the MVP.** In the MVP, no record goes away because
   of its age. When disk space is low, storage stops and the Recorder reports it (D6, D11, D18).
   After the MVP, a maximum size always applies, and an expiry period applies only if a person
   sets it. They remove the oldest records (D38).
4. **`Storage` operates like a file system.** It holds entries, and does not know what is in them.
   The Recorder has a `Storage`, and has its own small Interface for records above it. `Storage`
   and HyperSpace do not change (D2, D26).
5. **One sequence of files for each kind** (D20). Each record is one S-expression on one line,
   with a number and a checksum (D24). The name of a source is data in a record, and never a file
   name.
6. **Damage and abrupt stops have rules** (D21). A number is never used for two records. A record is confirmed only after a flush. Files
   only grow. A new record never goes after damaged bytes. A reader reports absent records, and
   never returns a damaged one as correct.
7. **A stored record is redacted, and not removed** (D26). `redact` also writes over each copy of
   the text in the files (D27). This is the one exception to "files only grow".
8. **UTC** (D1, D3). Log records and history have UTC times on the bus and on disk. The order of
   records is the order of arrival at the Recorder, and never a time.
9. **The current primary Registrar is the last one announced.** A primary that hears a different
   one becomes a secondary. Only the primary stores and restores the history.
10. **A change of meaning increases a protocol version** (D8), as a change of syntax does. Thus
    `registrar` changes from 2 to 3, and `recorder` from 0 to 1.
11. **A command never changes to direct access of the store by itself.** A person gives
    `--bootstrap`, `-b`, for that (D23).

The plan has all of the decisions, D1 to D38, with the work that each one leaves for later.

## Convergence (P4)

- *History.* A stored history record never changes. Its key is the topic path of the Service with
  the time when the Registrar first knew it. Each side merges by union on the key. Union is
  commutative, associative and idempotent, so repeated, late and out-of-order replies give the
  same result.
- *Changes.* A change has a number from the one writer of the store. The largest number is
  applied, and a redact is final. The result thus does not depend on the order in which a reader
  finds the changes.
- *Election.* All Registrars get the announcements from one MQTT server, in the same order. They
  thus agree on the last one.
- *No clock* is compared between hosts for any of these.

## Alternatives that were not selected

| Alternative | Reason |
|---|---|
| One file for each source | One flush of 128 active sources took 672 ms, and 39 ms with one sequence. Sources only increase, because each process is a new one |
| JSON on each line | One more form than the bus has. In a measurement it was larger, and slower to write and to read |
| SQLite first | It comes after the MVP, with the same contract tests. Files are also what StoreForward can send |
| One function, `record`, with a sub-command | No other Interface has one. FunctionGate allows or denies a function by its name, so it could not deny only `redact` |
| The names `store` and `restore`, or `create` | In Aiko Services, `add` puts an item in a container, and `create` makes the container. A record is an item |
| More functions in `Storage` | `Storage` must not know what is in its entries. HyperSpace uses the same Interface |
| A redact mark with no change to the old bytes | The text stays in the file, and usual tools find it |

## Principles

| Principle | How the decision complies |
|---|---|
| P1 | Requests and replies are one-way messages. A reader counts the messages. After a timeout it shows an incomplete reply, or asks again |
| P2 | One process writes a store. All calls are on the event-loop thread. Gap: a flush stops that thread while it operates. Epic E3 measures it on an SD card. If it is slow, a writer thread with a bounded queue does the writes |
| P3 | Each request has a response topic and a deadline. State is observed as shared variables |
| P4 | See "Convergence" |
| P5 | The Registrar, the Recorder and the Dashboard find each other by protocol |
| P7 | The Recorder has a `Storage`, and is not one. All Implementations can be replaced |
| P9 | Each buffer and each reply has a bound and a policy. Disk use has a limit that stops storage |
| P10 | One set of functions for all kinds, one record form and one storage mechanism |
| P12 | Each function is on the allow list by its name. `update` and `redact` are on it only with `--allow_change`. No data from the bus is evaluated or becomes a file name |
| P13 | Records stay at the site where they are made. StoreForward can move them later |

P6 and P8 are not affected. No principle changes.

## Consequences

- A Dashboard and a new Registrar can show what occurred before they started.
- `recorder:1` has `exit()` to end its process, and denies `stop`. One set of these names for all
  of Aiko Services is separate work.
- Each client on the bus can read stored log records, as it can read live ones today. Access
  control waits for CP-C.
- In the MVP, disk use increases until storage stops. The limits of D38 and roll-ups come after
  the MVP.
- A `redact` cannot reach a copy that left the store: a backup, or old blocks in an SSD or SD
  card.
- Decision 10 is a rule for all protocols. `s_02` has it for syntax only. Epic E5 proposes the
  change to `s_02` when the source obeys it (G3).

## Evidence (G5)

- `documentation/design/recorder/recorder_mvp_plan.md`: decisions, tests and measurements.
- `documentation/design/recorder/record_form.md`, section 7: tests of the record form, with
  180,000 lines, 10,000 simulated power failures and 36,000 simulated starts.
- The principles P1 to P5, P7, P9, P10, P12 and P13. ADR-002, ADR-023 and ADR-029.
- Not tested yet: a real power failure, a Raspberry Pi and an SD card. Epic E3 does these.

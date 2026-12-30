---
title: "ADR-032 — What is acquired is released (P14)"
description: Mints P14. The code that acquires a resource gives a function that
  releases it, and each test leaves its process as it was. Records as deferred
  amendment DA-7 that an Actor has no such function today
type: adr
audience: [project-lead, architects, developers, ai-coding-agents]
status: proposal
ste: adapted
related: [ReadMe, ../p_00_DesignPrinciples, ../p_01_PrinciplesGovernance,
  ../e_06_TestingStrategy]
last_updated: 2026-12-30
---

# ADR-032 — What is acquired is released (P14)

**Proposed 2026-12-30.** The project lead directed this principle in a working session. The
wording is from Claude, and the merge of this change is the project lead's acceptance (G2). The
number is claimed in this change.

## Context

An Aiko Services process has one event loop, one MQTT connection and one set of
registrations. All Services in the process share them. A timer, a mailbox or a message
handler that stays behind thus has an effect on code that did not make it.

The tests show this most, because one process runs many of them. A test passes alone and
fails after a different one, or the reverse. The project lead saw this in many sessions with
AI assistants. In the last case, a fixture removed its message handlers, but not their names in
the list of wildcard topics. Later tests got each message several times.

A measurement on 2026-12-30 found that 655 of 2,464 unit tests leave something behind, and that
636 of them leave a message topic. The main cause is that an Actor registers mailboxes, a message handler and itself, and has no function
that releases them.

## Decision

1. **Adopt P14** in `p_00_DesignPrinciples.md`, in Tier 3 (disciplines). The full wording is
   there.
2. **The test fixture enforces it for unit tests.** `tests/unit/conftest.py` restores the timers,
   mailboxes, message handlers, Services and current directory after each test.
   `AIKO_TEST_REPORT_LEAKS=1` lists the tests that left something.
3. **DA-7: an Actor releases what it registered.** One function removes its mailboxes, message
   handlers, timers, Leases and registration. It is promoted into P14 when the source, tests,
   documentation and examples comply. A leak in a test can then be a failure.

## In-play assessment (G3)

New code can comply today. Each resource in the rule has a function that releases it:
`remove_timer_handler()`, `remove_mailbox_handler()`, `remove_message_handler()`,
`Lease.terminate()` and `remove_service()`. All unit tests pass in one process, in the usual order
and in the reverse order.

Known violations, to schedule:

- `ActorImpl` has no function that releases its registrations (DA-7).
- `Process.remove_service()` makes the count of Services smaller, and `add_service()` can then use
  the id of a live Service again.
- The Dashboard does not call `_service_frame_stop()` for a page at quit, at a crash or at a change
  of the window size.

## Consequences

- Reviews cite P14 for a handler, timer, thread, process or file with no release.
- The fixture hides a leak from the next test, and does not correct it. The report shows where to
  correct it.
- The private DA register needs an entry for DA-7 that agrees with this record.

## Evidence (G5)

- `src/aiko_services/tests/unit/conftest.py` and `test_isolation.py`, and the report of leaks on
  2026-12-30.
- `e_06_TestingStrategy.md`, "Fixtures reset process-global state" (2026-09-27 and 2026-11-02).
- `documentation/concepts/process.md`, "Suspected bug — Service id reuse".

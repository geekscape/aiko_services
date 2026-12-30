---
title: Aiko Services Architectural Decision Records — registry and index
description: The append-only ADR registry — every ADR number, its status
  (written, claimed by a plan, reserved, or free) and the numbering
  discipline
type: index
audience: [project-lead, architects, developers, ai-coding-agents]
status: operational
ste: adapted
related: [../p_01_PrinciplesGovernance, ../p_00_DesignPrinciples]
last_updated: 2026-12-29
---

# Aiko Services Architectural Decision Records

This directory holds the ADRs, which are append-only records of architectural decisions.
Governance rule **G2** needs one for every Design Principles change (adoption, amendment,
deferral promotion, retirement). Use one for any decision worth a durable rationale.

## Conventions

- **Naming:** `ADR-NNN_ClearName.md` (three-digit number, CamelCase ClearName — consistent with
  the constitution's `G_II_ClearName` and the `AS-RFC-NNN` conventions).
- **Numbers are owned by this registry**, not by memory or by plans: claim a number by adding a
  row here in the same change that creates the file. Numbers are never reused. A superseded ADR
  keeps its number and gains `status: superseded` plus a pointer to its successor.
- **Reserved rows:** an ADR maintained in the private constitution keeps its registry row
  here as "[Reserved for private item]". The number stays claimed, append-only integrity
  holds, and the record publishes if and when its subject matter does.
- **Front-matter:** `type: adr`. `status: proposal` → `normative` (accepted) → `superseded`,
  per the closed vocabulary (`../t_02_OkfTaxonomy.md`).
- **Body:** Context, Decision, Consequences, and the evidence trail (principle numbers,
  critique U/S items, review sections) per G5.

## Registry

| ADR | Title / subject | Status | Claimed by |
|-----|-----------------|--------|------------|
| 001 | *(released 2026-07-13 — was only a placeholder series-anchor citation, never written; number retired unused)* | released | — |
| [002](ADR-002_SExpressionWireEncoding.md) | S-expressions over JSON/protobuf (wire encoding rationale) | normative (founding decision; backfill record written 2026-07-13) | s_00_Specifications §1.1 |
| [003](ADR-003_UidAddressSpaces.md) | HyperSpace/Storage UID address-space allocation — 48-bit MAC-style spaces [leading nibble 0 = Aiko Services development, f = Aiko Services future, 1–e third parties], class-octet / identity-octets split, space-fill extension embedding | normative (accepted 2026-09-01) | Storage UID mode 3 rollout — shared specification with the CRC-cards session |
| 004 | — | free | |
| 005 | — | free | |
| 006 | Agent in the interface chain; thin-interface constraint; cognition boundary rule | claimed | e_03_FirstClassAgents T1 |
| 007 | A2A adopted at the edge only, never internal | claimed | e_03_FirstClassAgents T16 |
| 008 | [Reserved for private item] | claimed | [Reserved for private item] |
| 009 | [Reserved for private item] | claimed | [Reserved for private item] |
| 010 | [Reserved for private item] | claimed | [Reserved for private item] |
| 011 | [Reserved for private item] | claimed | [Reserved for private item] |
| 012 | Test by methodology, not by habit (M1–M4) | claimed | e_06_TestingStrategy §8 |
| 013 | Golden traces are blessed recordings | claimed | e_06_TestingStrategy §8 |
| 014 | Self-exercising tests assert negative and boundary facts | claimed | e_06_TestingStrategy §8 |
| 015 | Foundational primitives are tested directly and adversarially | claimed | e_06_TestingStrategy §8 |
| 016 | The wire protocol is a cross-language contract; conformance is mandatory | claimed | e_06_TestingStrategy §8 |
| 017 | [Reserved for private item] | normative (accepted 2026-07-08) | [Reserved for private item] |
| 018 | [Reserved for private item] | normative (accepted 2026-07-08; amended 2026-07-09) | [Reserved for private item] |
| 019 | [Reserved for private item] | normative (accepted 2026-07-09) | [Reserved for private item] |
| 020 | [Reserved for private item] | normative (accepted 2026-07-09) | [Reserved for private item] |
| [021](ADR-021_SynthesizedDefaultInit.md) | Synthesized default `__init__` for composed components; `PROTOCOL` class attribute; explicit constructors always win | normative (accepted 2026-07-13) | [Privately maintained rollout] |
| [022](ADR-022_CompositionBoundary.md) | The composition boundary (three exempt categories) and retrospective normalization of pre-gate source through e_10 | normative (accepted 2026-07-13) | p_00 P7 amendment 2026-07-13 [rollout privately maintained] |
| [023](ADR-023_GuardedEvalDefaultDeny.md) | Guarded evaluation and default-deny method exposure — adopts CP-E (mobile code only through the sandboxed interpreter, never unguarded `eval()`) and mints **P12**; per-method allow/deny lists, CRUD at runtime under governed control | normative (accepted 2026-07-13; decision 6 added at acceptance — isolated dev deployments may run allow-all, policy only, advertised, never externally reachable) | p_00 P12 / p_02 CP-E adoption record |
| 024 | Reserved by another session's pending proposal | claimed | [Privately maintained] |
| [025](ADR-025_RemoteDisplayAbstraction.md) | Remote display abstraction — the `display:0` composite of three aspect Interfaces, aspects advertised as tags, the key map on the device, settings as one Parameters-shaped declaration, a bounded leased in-band frame mirror (CP-F gray area) | normative (accepted 2026-09-27; amended 2026-10-23, 2026-11-02) | `src/aiko_services/actors/display/` (Epic 1 of the display work) |
| [026](ADR-026_DaemonSupervision.md) | Daemon supervision — the operating system starts one daemon for each host (the ProcessManager), a `DaemonSupervisor` Interface with one Implementation for each platform, `render` before `install`, and Supervisor recorded as an aspect for composition later | normative (accepted 2026-10-21) | `src/aiko_services/main/daemon_supervisor/` (Epic 0 of the aiko01 work) |
| 027 | — | free (but see the note below) | |
| [028](ADR-028_PowerManagement.md) | Power management — one `PowerManager` Interface that extends Actor, with an Implementation for each platform (a power management module, Linux, macOS and a mock), property tokens rather than aspect tags, a power hold that outlives the process that sets it, a release that happens only in the shutdown hook and never on a restart, safe and unsafe postures as `ProcessManager` has them, a quiesce mode before the power ends with a read-only remount at the floor voltage, and an explicit rendered grant for the two privileged operations | proposal (2026-11-05, waits for the lead's acceptance) | `src/aiko_services/actors/power_manager/` (the power manager work) |
| [029](ADR-029_UnreliableLinksStoreForward.md) | Unreliable links are crossed by StoreForward, and the edge never depends on a remote broker — mints **P13**; the remote Stream protocol over MQTT recorded as a known gap; the coherent StoreForward layer under remote Streams is DA-6 | normative (accepted 2026-11-24) | p_00 P13 adoption record |
| [030](ADR-030_StoreForwardDesignCriteria.md) | StoreForward design criteria DC1 to DC4, the place of the state as a deployment option (`store_state`), the MQTT transport with an answer after the apply, and the P13 amendment for a remote MQTT server as the transport | normative (accepted 2026-12-18) | p_00 P13 amendment 2026-12-18 |
| [031](ADR-031_RecorderStoreAndHistory.md) | The Recorder keeps log records and the history of other Services on disk, as one sequence of checked lines for each kind; the Registrar restores its history from it, with UTC times; a primary that is no longer announced becomes a secondary | proposal (2026-12-29, waits for the lead's acceptance) | `documentation/design/recorder/` (the Recorder MVP) |
| [032](ADR-032_ReleaseWhatIsAcquired.md) | What is acquired is released — mints **P14**; each test leaves its process as it was; a release function of an Actor is DA-7 | proposal (2026-12-30, the merge is the lead's acceptance) | p_00 P14 adoption record |
| 033+ | next free numbers | free | |

**Note on 027.** This registry shows 027 as free, and an ADR-027 that adopts P11 is written on a branch that is not merged. The registry owns the numbers, so 027 stays free here until that work claims it. The power management move took 028 rather than 027, so that the two cannot collide.

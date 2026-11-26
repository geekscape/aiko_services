---
title: StoreForward design documents — index
description: Index of the pluggable transports design, its plan and the six
  A4 diagrams of the current and the next StoreForward design
type: index
audience: [project-lead, architects, developers, ai-coding-agents]
status: proposal
ste: adapted
related: [store_forward_transports_design, store_forward_transports_plan,
  ../../concepts/store_forward]
last_updated: 2026-11-26
---

# StoreForward design documents

These documents are a proposal. They wait for the approval of the technical lead.

| Document | Content |
|----------|---------|
| [store_forward_transports_design.md](store_forward_transports_design.md) | The design: one link protocol, HTTP[S] and MQTT[S] transports, store policy, function calls, the MQTT Connection, chaos tests, telemetry |
| [store_forward_transports_plan.md](store_forward_transports_plan.md) | The plan: Phase X0 to X13. X1 to X5 are the MVP |

## Diagrams

Each diagram is one A4 page. The `.html` file is the source. GitHub shows the `.svg` and
`.png` files as pictures.

| Diagram | Current design (v0, HTTP) | Next design (proposal) |
|---------|---------------------------|------------------------|
| Sequence | [current](diagrams/store-forward-current-sequence.svg), landscape | [next](diagrams/store-forward-next-sequence.svg), landscape |
| States | [current](diagrams/store-forward-current-states.svg), landscape | [next](diagrams/store-forward-next-states.svg), landscape |
| Store layout | [current](diagrams/store-forward-current-store-layout.svg), landscape | [next](diagrams/store-forward-next-store-layout.svg), portrait |

The current diagrams show master `44612a7`. The reader rule for the first sequence of a new
writer is not on that commit, so the diagrams do not show it.

---
title: "ADR-030 — StoreForward design criteria, the place of the state, and MQTT with an answer after the apply"
description: Four design criteria bind each StoreForward transport and
  application. The place of the StoreForward state is a deployment option
  (store_state). The MQTT transport answers "okay" only after the receiver
  has applied the data. Amends P13 so that a remote MQTT server can carry
  the StoreForward transport
type: adr
audience: [project-lead, architects, developers, ai-coding-agents]
status: normative
ste: adapted
related: [ReadMe, ADR-029_UnreliableLinksStoreForward, ../p_00_DesignPrinciples,
  ../../documentation/concepts/store_forward,
  ../../documentation/elements/media/store_forward_base]
last_updated: 2026-12-18
---

# ADR-030 — StoreForward design criteria, the place of the state, and MQTT with an answer after the apply

**Accepted 2026-12-18.** Directed and approved by the project lead, in the review of the
StoreForward over MQTT plan (G2). The number is claimed in this change.

## Context

ADR-029 made StoreForward the way to cross an unreliable link (P13). It named a pull
transport (HTTP, available) and a push transport (MQTT, planned). The HTTP transport keeps
StoreForward state at both ends: the `SegmentStoreForward` Actor at the edge holds the
outbox, and the Actor at the receiver holds the inbox.

A new deployment needs a different shape. The edge keeps all of the state. The receiver, in
a cloud, keeps none: its Pipeline applies each segment to a database and answers. The only
MQTT server is in the cloud. The edge has no MQTT server and no inbound port.

P13 says that an edge process does its work with no remote MQTT server. A remote MQTT server
as the transport needs a precise reading of that rule.

## Decision

1. **Four design criteria** bind each StoreForward transport and each application:

   - **DC1, one store layout.** The directories and files of the store are the same for each
     transport. Each location is a parameter. The layout improves for all transports
     together.
   - **DC2, a transparent, pluggable transport.** A transport is selected at deployment.
     StoreForward, the application Pipelines, their PipelineElements and the Frame data do
     not change when the transport changes.
   - **DC3, the place of the state is a deployment option:** the sending end, the receiving
     end, or both ends. With bidirectional data, each direction can have a different option.
   - **DC4, strict order when selected.** The option `ordered` (default true) keeps the order
     of each writer. With the state at the sending end, the sender keeps the order: one
     segment at a time, in sequence order. With the state at both ends, the reader keeps it.

2. **The parameter `store_state`** has the values `producer` (the sending end), `consumer`
   (the receiving end) and `both`. Its default is `both`, so an existing deployment does not
   change.

3. **The MQTT transport answers after the apply.** The sender publishes one segment with QoS 1
   and starts a time limit. The receiver checks the size and the sha256, applies the segment,
   and only then publishes `okay`. Any other result is a failure: `fail` with a reason, no
   answer before the time limit, a lost connection, or a restart. After a failure, the segment
   stays at the sender, and the sender sends it again after a back-off. The receiver never
   decides to send again. Thus a duplicate is normal, and the receiver applies data
   idempotently (P13).

4. **Each message carries the protocol identifier** in its short form, `store_forward:0`, as
   its second item. A receiver that finds a different identifier answers `fail protocol` and
   does not decode the segment. Thus two ends at different versions lose no data: the segments
   wait at the sender until the versions agree.

5. **P13 amendment.** A remote MQTT server can carry the StoreForward transport. The data path
   does not depend on it: the data stays on the edge disk until the receiver answers that it
   applied the data. An outage of the server or of the link delays the data, and loses none.
   The edge process still starts and works with no MQTT server. Its own process connection
   (`main/message/mqtt.py`) does not use the remote server.

## In-play assessment (G3)

The HTTP transport with `store_state: both` complies today. The MQTT transport, the
`producer` option, a sender PipelineElement and a null transport are new work. Their tests of
link failure come before any claim of robustness (P13). The `consumer` option, HTTP with
`producer`, and a segment split over several messages are later work.

## Consequences

- A review cites DC1 to DC4 for each change to StoreForward or to a transport.
- With `store_state: producer`, a lost answer causes a second apply. Each receiver that keeps
  no state must apply idempotently, for example with `ON CONFLICT DO NOTHING`.
- The HTTP answer word changes from `ok` to `okay`, so that HTTP and MQTT share one answer
  vocabulary. The two ends of an HTTP link must change together.
- `documentation/concepts/store_forward.md` gets the option and the MQTT transport when they
  are implemented.

## Evidence (G5)

- ADR-029 and P13 (2026-11-24): the StoreForward layer, its pull and push transports, and
  DA-6.
- The StoreForward over MQTT plan, reviewed and approved by the project lead on 2026-12-18.
- The paho-mqtt client and the existing `SegmentStoreForward` retry, back-off and
  `acknowledge()` (`main/store_forward/store_forward.py`), which the MQTT sender reuses.

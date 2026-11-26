---
title: StoreForward — pluggable transports, design for the next iteration
description: One StoreForward protocol with the same SPI, sequences and states
  on every transport. HTTP[S] and MQTT[S] are the first two transports. Adds
  store policy, priority, schedules, compression, function calls, a stronger
  MQTT Connection, chaos tests, telemetry and a Dashboard plug-in
type: design
audience: [project-lead, architects, developers, ai-coding-agents]
status: proposal
ste: adapted
related: [store_forward_transports_plan, ../../concepts/store_forward,
  ../../concepts/connection, ../../concepts/scheme,
  ../../concepts/dashboard_plugin,
  ../../elements/media/store_forward_base,
  ../../../constitution/p_00_DesignPrinciples,
  ../../../constitution/p_02_CandidatePrinciples]
last_updated: 2026-11-26
---

# StoreForward — pluggable transports, design for the next iteration

**Status:** proposal, 2026-11-26. It waits for the review and approval of the technical lead.
No code changes with this document. The plan is in
[store_forward_transports_plan.md](store_forward_transports_plan.md).

## 1. Summary

StoreForward moves segments (files) and function calls across a link that is not always
available. Today it has one transport, HTTP. This design makes the transport a plug-in.
HTTP[S] and MQTT[S] are the first two. Every transport has the same SPI, the same sequences
and the same states. Thus an application, a Pipeline and an operator see no difference when
the transport changes.

The design has three parts:

1. **The link protocol.** Seven messages move a segment: offer, accept, chunk, progress,
   complete, verified and acknowledge. The HTTP transport already does these seven steps as
   requests and responses. The MQTT transport does them as messages. Section 4.
2. **The store.** Policy says which end keeps files, how many, in which order they go, and
   when. Section 6.
3. **The MQTT Connection.** The transport needs a Connection that survives failure. The
   framework Connection does not survive failure today. Section 9.

The first delivery is small: the MQTT transport at parity with the HTTP transport, with its
own strong connection, and tests that inject faults. That is the MVP. All other parts of this
design come after the MVP. Section 13 gives the division.

**Six diagrams** belong to this design, one A4 page each, in [diagrams/](diagrams/):

| Diagram | Current design (v0, HTTP) | Next design |
|---------|---------------------------|-------------|
| Sequence | `store-forward-current-sequence` | `store-forward-next-sequence` |
| States | `store-forward-current-states` | `store-forward-next-states` |
| Store layout | `store-forward-current-store-layout` | `store-forward-next-store-layout` |

## 2. Goals and limits

Goals, in the order of the request:

| # | Goal | Section | MVP |
|---|------|---------|-----|
| 1 | Transports are plug-ins with one SPI, one set of sequences and one set of states | 3, 4, 5 | yes |
| 2 | HTTP[S] and MQTT[S] are the first two transports | 4.3, 4.4 | MQTT. TLS options parsed, with one test |
| 3 | Options for where files are stored, with a `queue_size` that removes old segments | 6.1, 6.2 | no |
| 4 | Function calls, immediate or scheduled, with data of many kinds | 7 | no |
| 5 | Both directions: calls, telemetry, parameter changes, software updates | 7.4 | segments only |
| 6 | Transfer priority order | 6.3 | no |
| 7 | Scheduled transfers | 6.4 | no |
| 8 | Compression | 6.5 | codec gzip only |
| 9 | An MQTT Connection that survives failure, proved by chaos tests | 9, 10 | for the link |
| 10 | Many MQTT Connections, local and remote | 9.3 | one for the link |
| 11 | `AIKO_MQTT_URL` | 9.4 | link URL only |
| 12 | MQTTS and TLS | 9.5 | prepared |
| 13 | Telemetry, logs and a Dashboard plug-in | 11 | basic |

Limits of this design:

- It does not change the segment format, the segment names or the reader and writer
  elements. `WriteStoreForward`, `ReadStoreForward` and `CommitStoreForward` stay as they are.
- It does not carry remote Streams or remote PipelineElements over StoreForward. That is
  deferred amendment DA-6 (ADR-029, proposed).
- It does not design the complex and hierarchical data structures of goal 4. Those come later.

**Compatibility with applications of today (a requirement).** StoreForward is in use today
for video segments, and it moves a file of any type. This design and its implementation keep
that:

- A file of any type is a segment, on every transport. StoreForward does not read the bytes.
- Video segments from `VideoWriteStoreForward` and text segments from `TextWriteStoreForward`
  both move on HTTP and on MQTT. The elements and a PipelineDefinition do not change.
- An application that uses the HTTP transport today works with no change. The `server` and
  `edge` commands and their options stay. So do the directories, the Actor commands, the
  share items and the state names.
- The conformance suite runs each case with three kinds of segment: text, video (MP4) and a
  file of random bytes (section 10.1).
- The MVP gate includes a video application of today, with no change to it, on both
  transports.

## 3. Layers

```
 Application        Pipelines, Actors, an operator with "cp"
 ─────────────────────────────────────────────────────────────────────────
 Elements           WriteStoreForward | ReadStoreForward | CommitStoreForward
                    today: text codec, video writer; more later
 ─────────────────────────────────────────────────────────────────────────
 Store              outbox, partial, inbox, sent        ◄── directories are
                    policy: custody, queue_size, order,     the durable state
                    schedule, retention           (section 6)
 ─────────────────────────────────────────────────────────────────────────
 Actor              SegmentStoreForward: one-way commands, share, retry,
                    sweep, link state, metrics    (no change to its surface)
 ─────────────────────────────────────────────────────────────────────────
 Link protocol      offer, accept, chunk, progress, complete, verified,
                    acknowledge, cancel           (section 4, the same on
                                                   every transport)
 ─────────────────────────────────────────────────────────────────────────
 Transport (SPI)    StoreForwardMessage           (section 5)
                    HTTP[S] pull | MQTT[S] push | later: ZMQ, others
 ─────────────────────────────────────────────────────────────────────────
 Connection         requests session | link MQTT Connection (section 9)
```

The store, the Actor and the elements do not know which transport is in use. A transport
does not touch the share of the Actor. These two rules exist today and they stay.

**A name.** The seam is the class `StoreForwardMessage`. Its header says why it is not named
"Transport": that word is the OSI name for TCP and UDP. This document says "transport" for an
implementation of the seam, because the request does. The class name does not change unless
the lead decides it (open question Q1).

## 4. The link protocol

### 4.1 Roles

A link has two ends. For one segment, the **sender** is the end that has the file and the
**receiver** is the end that gets it. Each end is a sender and a receiver, because segments
move in both directions.

The words *upstream* and *downstream* are for the store policy in section 6. Upstream is the
sender of a segment. Downstream is its receiver.

The HTTP transport also has a **server** role and an **edge** role. Those roles say which end
opens the connection. They are a property of that transport only. With MQTT, each end is a
client of an MQTT server, and the two ends are equal.

"Equal" is about the protocol only. It does not say where the MQTT server is. Section 4.4
gives the server arrangements. The MVP must support one MQTT server in the cloud, which both
senders use.

### 4.2 The seven steps

This is the sequence for one segment. It is the same on every transport.

```
 Sender Actor     Sender transport                Receiver transport    Receiver Actor
     │ send_segment      │                               │                     │
     │──────────────────►│ 1 offer ID NAME SIZE SHA256   │                     │
     │   hashing         │──────────────────────────────►│ makes or finds the  │
     │                   │ 2 accept ID OFFSET            │ part: OFFSET is the │
     │   connecting      │◄──────────────────────────────│ resume point        │
     │                   │ 3 chunk ID OFFSET bytes  ...  │                     │
     │   sending         │──────────────────────────────►│ appends at OFFSET   │
     │                   │ 4 progress ID OFFSET     ...  │ only                │
     │                   │◄──────────────────────────────│                     │
     │                   │ 5 complete ID                 │                     │
     │   verifying       │──────────────────────────────►│ sha256, then move   │
     │                   │ 6 verified ID STATUS          │ the part to inbox   │
     │   done            │◄──────────────────────────────│ received.id ok ────►│
     │   (file to sent)  │ 7 acknowledge ID SHA256 STATUS│                     │
     │   acked           │◄──────────────────────────────│◄────────────────────│
```

| Step | Message | Direction | Rule |
|------|---------|-----------|------|
| 1 | `offer` | sender to receiver | Carries the envelope (section 7.1). It is safe to send again |
| 2 | `accept` | receiver to sender | `OFFSET` is the size of the part that the receiver holds. Zero for a new segment |
| 3 | `chunk` | sender to receiver | Bytes at `OFFSET`. The receiver appends a chunk only at its own offset. It discards a chunk below its offset as a duplicate |
| 4 | `progress` | receiver to sender | The offset of the receiver. It confirms what arrived. If a chunk is missing, it tells the sender where to start again |
| 5 | `complete` | sender to receiver | All bytes were sent |
| 6 | `verified` | receiver to sender | `ok`, `failed_sha256`, `failed_store` or `rejected_version`. After the MVP, also `rejected_call`. On a failure the receiver discards the part |
| 7 | `acknowledge` | receiver Actor to sender Actor | The application-level confirmation. It is at-most-once, as it is today |

`cancel ID` can go in each direction at any step.

Three properties make the sequence safe on a transport that delivers a message twice or loses
a message:

- **Idempotent by offset.** A duplicate chunk changes nothing. A lost chunk makes a gap. The
  receiver does not write after a gap. It sends `progress` with its offset, and the sender
  starts again from there.
- **Idempotent by id.** A duplicate `offer` or `complete` for a known id gives the same answer
  again. A `complete` for a segment already in the inbox gives `verified ok`.
- **Verified at the end.** The sha256 of the whole file decides. Nothing reaches the inbox
  before it agrees.

**Flow control.** The sender keeps at most `window` chunks ahead of the last `progress`
offset. The receiver sends `progress` at least every `window / 2` chunks, and after a period
with no chunk. The window is a rule of the protocol, and not of one language (P1, DA-4). With
HTTP the window is one, because each `PATCH` waits for its response.

**Versions.** `offer` carries the protocol version. The first version is `1`. Version `0` is
the HTTP route contract of today. A receiver that does not know a version answers
`verified ID rejected_version` (candidate principle CP-G).

### 4.3 HTTP[S] binding

The HTTP transport stays as it is. The table shows that it already has the seven steps.

| Step | HTTP today |
|------|------------|
| offer | `POST /data/<id>` with `{name, size, sha256}` |
| accept | Response 201 with `Upload-Offset` |
| chunk | `PATCH /data/<id>` at `Upload-Offset` |
| progress | Response 204. Response 409 carries the true offset |
| complete | `POST /data/<id>/complete` |
| verified | Response 200, 422 (`failed_sha256`) or 507 (`failed_store`) |
| acknowledge | `(acknowledge ...)` on `GET /out`, or on `POST /in` |
| cancel | `(cancel ID)` on `/in` or `/out` |

In the other direction the edge end pulls. The server end makes the `offer` as
`(fetch_segment ...)` on `/out`. The edge end reads the bytes with `GET /data/<id>` and a
`Range` header. The offset in the `Range` header is the `accept`.

Changes to the HTTP transport, all after the MVP: the envelope fields of section 7.1 in the
`POST` body, the protocol version, and HTTPS with the TLS options of section 9.5.

### 4.4 MQTT[S] binding

Each end connects to one MQTT server, the **link server**. The link server can be at one end
of the link or at a third place. The link uses its own MQTT Connection (section 9.2). It does
not use the Connection that the process has to its local MQTT server.

**MQTT server arrangements.** Each end has its own `--link_url`. So the design does not fix
where the MQTT servers are. Three arrangements are supported:

| Arrangement | MQTT servers | How the link works | When |
|-------------|--------------|--------------------|------|
| A. One server in the cloud | One, in the cloud. None at the edge | Both ends are clients of the cloud server. The cloud sender and the edge sender both publish to it. The edge end opens one outbound connection, so an edge firewall needs no inbound rule | **MVP, necessary** |
| B. A server in the cloud and a server at the edge, not joined | Two | The link is as in A: both ends use the cloud server for the link. The edge server is for the edge only: its Registrar, its Dashboard and its local Services. The edge process has two Connections, one to each server | MVP. The two Connections are independent (section 9.2) |
| C. A server in the cloud and a server at the edge, joined by a bridge | Two, with the link topic root bridged in both directions at QoS 1 | Each end is a client of its own local server. The bridge between the servers carries the link topics across the WAN | The design supports it. It is tested after the MVP |

Rules that make all three work:

- The edge end opens connections outward only. A firewall at the edge must let one
  outbound TCP port through. `wss://` on port 443 is the choice where only web traffic is permitted
  (section 9.4).
- The edge does its work when the cloud server cannot be reached. Segments wait in the outbox
  (P13).
- The link protocol does not depend on what an MQTT server or a bridge keeps. Offsets, ids and
  the sha256 make the transfer safe from end to end.
- In arrangement C a bridge can fail while each end stays connected to its own server. Then no
  last will arrives. The third link rule below finds that failure: an answer from the peer in
  the last `link_timeout` seconds.

**Topics.** A link has an identifier, `link_id`, that is one token. Each end has an end name,
which is one token from the configuration, for example `edge` and `center`. All topics of a
link are below one root:

```
 <namespace>/store_forward/<link_id>/<end>/in        commands to this end
 <namespace>/store_forward/<link_id>/<end>/data      chunks to this end
 <namespace>/store_forward/<link_id>/<end>/state     presence of this end (retained)
```

The suffixes `in` and `state` have the meaning that they have for every Actor. The suffix
`data` is new. It keeps the bytes away from the commands, so that a large transfer does not
delay a command.

**Messages.**

| Step | MQTT message | Topic | QoS |
|------|--------------|-------|-----|
| offer | `(offer ID NAME SIZE SHA256 VERSION [ENVELOPE])` | peer `in` | 1 |
| accept | `(accept ID OFFSET)` | peer `in` | 1 |
| chunk | One chunk frame (below) | peer `data` | 1 |
| progress | `(progress ID OFFSET)` | peer `in` | 1 |
| complete | `(complete ID)` | peer `in` | 1 |
| verified | `(verified ID STATUS)` | peer `in` | 1 |
| acknowledge | `(acknowledge ID SHA256 STATUS)` | peer `in` | 1 |
| cancel | `(cancel ID)` | peer `in` | 1 |
| presence | `(present END UTC)`. The last will is `(absent END)` | own `state`, retained | 1 |

A **chunk frame** is one MQTT payload. It has a text header line and then the bytes:

```
 chunk <id> <offset> <length>\n<length bytes>
```

The header is text so that a person can read it in a capture. The bytes are not encoded. The
default chunk size is 64 KiB, the same as HTTP. It is a parameter, because some MQTT servers
have a small payload limit.

`ENVELOPE` holds only the optional fields of section 7.1. The MVP does not send it.

**Delivery.** QoS 1 and a persistent session give at-least-once delivery between a client and
the MQTT server. They do not give it from end to end. The link protocol does that, with the
offsets, the ids and the sha256. A transport must not depend on the MQTT server to keep
messages. The durable copy is the file in the outbox.

**Link state.** The link is up when three things are true:

- The link Connection is in the state `subscribed` (section 9.2).
- The retained `state` of the peer is `present`.
- The peer answered in the last `link_timeout` seconds.

Each end sends `(present ...)` again every `link_timeout / 2` seconds.
The events are `link_up` and `link_down`, as they are today.

**Pull or push.** HTTP is pull: only the edge end opens a connection. MQTT is push: each end
publishes when it has something. The sequence and the states are the same.

**Why bulk data over MQTT is permitted here.** The concept document says that nothing large
travels over MQTT. Candidate principle CP-F says the same for the framework. The reason is
that large payloads delay the control messages of every Service. This design keeps that
reason and changes the rule for one case. The link Connection is a separate Connection. It
carries only StoreForward topics. Chunks have a bound, a window and their own topic. So the
control plane of the local MQTT server is not touched. This needs an ADR (section 14, ADR-B).

### 4.5 What stays the same on every transport

| Item | Same on every transport |
|------|-------------------------|
| Actor commands | `send_segment`, `fetch_segment`, `acknowledge`, `cancel`, `forget` |
| Sender states | `queued`, `hashing`, `offered`, `connecting`, `sending`, `fetching`, `verifying`, `done`, `acked`, `cancelled`, `failed_*`, `rejected_*` |
| Receiver states | `receiving`, `verifying`, `ok`, `failed_sha256`, `failed_timeout`, `failed_store` |
| Link events | `link_up`, `link_down`, and the cause token |
| Limits | Segment size, chunk size, concurrent transfers, every queue bound |
| Retry rules | Back-off from 60 s to 3600 s with a fresh id. An offer is made again after 600 s |
| Store layout | Section 6 |
| Share items and metrics | Section 11 |

No state name changes. The HTTP transport keeps `failed_http_<status>`, so that an
application that reads it today still works. The MQTT transport uses `failed_mqtt_<detail>`.
The pattern is `failed_<transport>_<detail>`.

Two states need a definition that holds for push and pull. `offered` means that the offer was
made and no `accept` came back yet. On a push transport that time is short. On a pull
transport it lasts until the peer polls. `fetching` is the name that a pull receiver gives to
step 3. A push transport does not use it.

A **conformance suite** proves the table. It is one set of tests that takes a transport as a
parameter. Each transport must pass all of it. Section 10.

## 5. The transport SPI

The SPI is the `StoreForwardMessage` class of today. It has six operations and two callbacks.
The MQTT transport implements it with no change to it.

| Operation | Purpose |
|-----------|---------|
| `start(on_command, on_event) -> endpoint` | Start threads and return a description of the endpoint |
| `stop()` | Stop threads and release sockets, with a bounded wait |
| `send_segment(job) -> bool` | Queue a segment for the peer. False when the queue is full |
| `fetch_segment(job) -> bool` | Queue a download that the peer offered |
| `send_command(payload) -> bool` | Queue one `(command ...)` for the peer |
| `cancel(segment_id)` | Release the resources of a transfer |

| Callback | Purpose |
|----------|---------|
| `on_command(payload) -> token` | A command arrived from the peer |
| `on_event(segment_id, event, detail)` | Progress of a segment, or a link event |

Rules for every transport, which are the rules of the HTTP transport today:

- No import of the framework, so that a test needs no event loop and no MQTT server.
- Every queue has a bound and the drop-newest policy (P9).
- The transport calls the callbacks on its own threads. The Actor posts each one to its own
  mailbox.
- Only the abstract methods of the Interface can be dispatched from a peer command (P12).

Additions to the SPI, all after the MVP:

- `capabilities() -> dict`. A transport says what it can do: `push`, `pull`, `max_chunk`,
  `tls`. The Actor uses it to choose limits. This agrees with candidate principle CP-M.
- Composition as an Interface with `Interface.default()`, as ADR-022 asks. It is a TODO in the
  header of the class today.
- The transport is selected by the scheme of a URL (section 9.4): `http`, `https`, `mqtt`,
  `mqtts`.

## 6. The store

### 6.1 Where files are stored

A segment can be kept at the upstream end, at the downstream end, at both, or at neither. Each
direction of a link has its own policy.

| Mode | Upstream (sender) keeps | Downstream (receiver) keeps | Delivery | Use |
|------|-------------------------|-----------------------------|----------|-----|
| `both` (default, as today) | The outbox until verified, then `sent/` (the directory `outbox/.sent/`) for `sent_max_age` | The inbox, then `done/` for `done_max_age` | At-least-once | Data that must not be lost, with an audit copy at each end |
| `upstream` | The outbox until verified, then `sent/` | The inbox only until the application commits. No `done/` | At-least-once | A receiver with little disk |
| `downstream` | The outbox until verified. No `sent/` | The inbox, then `done/` | At-least-once | A sender with little disk, for example a small edge device |
| `none` | Nothing after the transfer. See `queue_size = 0` | Nothing after the commit | At-most-once when `queue_size = 0` | Live data whose loss is acceptable |

In the first three modes the sender keeps a file until the receiver has verified it. That is
the custody rule of P13 (ADR-029, proposed) and it is not an option.

**When neither end can store: `queue_size = 0`.** The outbox holds nothing. A segment goes to
the peer at once if the link is up. If the link is down, the overflow policy of section 6.2
decides. With `drop_newest`, the segment is discarded and counted. With `block`, the writer
waits, and a Pipeline slows down. The delivery is at-most-once. This is a legitimate mode for
live telemetry, and it is the P13 exception. Three things make it honest:

- The mode is explicit. It is never the default.
- Each discarded segment is counted in `queue.dropped` and logged.
- The share item `custody` shows the mode, so that an operator sees it.

A transfer in progress still uses a part file at the receiver, in each mode. It is removed
when the transfer ends.

### 6.2 `queue_size` and the removal of old segments

The queue is the set of segments in the outbox that are not yet verified. Three bounds apply.
A bound of zero means no limit, but `queue_size = 0` has the meaning of section 6.1.

| Parameter | Bound | Default |
|-----------|-------|---------|
| `queue_size` | Number of segments | No limit, as today |
| `queue_bytes` | Total bytes | No limit, as today |
| `queue_age` | Age of the oldest segment, in seconds | No limit, as today |

When a bound is passed, the **overflow policy** applies:

| Policy | Effect | Use |
|--------|--------|-----|
| `drop_oldest` | Remove the oldest segments until the bounds hold | Telemetry, where new data is worth more |
| `drop_newest` | Refuse the new segment | Data where the first record is worth more |
| `block` | The writer waits. A `WriteStoreForward` element holds its frame | Data that must not be lost, with a source that can wait |

A removed segment is lost data. So each removal is counted (`queue.dropped`), logged with the
segment name, and raises `queue.alert`. The default stays no limit with an alert, because a
silent loss is worse than a full disk that an alert announces.

`queue_alert_s` stays. A new `queue_alert_bytes` gives the same alert for size.

The retention of delivered files stays: `sent_max_age` at the sender and `done_max_age` at
the reader. A new `sent_size` and `done_size` bound them by number too.

**Ordered readers.** `ReadStoreForward` applies the segments of one writer in sequence order.
If `drop_oldest` removes a segment, the reader sees a gap. It waits for `gap_timeout` and then
continues. So `drop_oldest` and an ordered reader work together, but slowly. A writer that
uses `drop_oldest` must say so in its design.

### 6.3 Transfer priority order

When more than one segment waits, the order policy chooses the next. The policy has two
parts: a class order, then an order in each class.

**Class.** The class of a segment comes from the suffix of its topic path, or from its
envelope. The default class order is `control`, `state`, `in`, `out`, then data. So a function
call or a parameter change passes a large file.

**Order in a class.**

| Order | Next segment | Use |
|-------|--------------|-----|
| `time` | The earliest creation time, from the envelope | Strict time order across writers |
| `fifo` (default) | The earliest arrival in the outbox | As today |
| `lifo` | The latest arrival | The freshest data first after a long outage |
| `size` | The smallest | Many small segments are not held by one large segment |

The number of concurrent transfers stays a bound (four today). Strict order needs it set to
one.

`lifo` and an ordered reader do not agree: the reader waits for the oldest sequence while the
sender sends the newest. The Actor logs a warning when it sees that combination.

### 6.4 Scheduled transfers

Three controls say when a segment can go:

| Control | Scope | Meaning |
|---------|-------|---------|
| `window` | A link direction | Times of day, in UTC, when transfers can start. For example `01:00-05:00` |
| `rate` | A link direction | The largest number of bytes for each second |
| `not_before` | One segment, in its envelope | The earliest time to send it |

A segment that waits for a control has the new sender state `held`. A class can be exempt from
`window`, and `control` is exempt by default. So a command arrives at once while bulk data
waits for the night.

When a function call must be invoked is a different control, `invoke_at`. It is in section
7.3.

### 6.5 Compression

Compression exists today in the text codec: `compress=gzip` makes a `.csv.gz` segment. That is
compression of the content, and it stays.

The new option is compression in the transport. The envelope field `encoding` says how the
bytes are encoded on the link: `identity` or `gzip`. The store at each end holds the original
bytes. The sha256 is of the original bytes. So the check does not depend on the encoding, and
a transport that has no compression can still receive the segment.

A sender does not compress a media type that is already compressed, for example `video/mp4`
or `image/jpeg`. Other algorithms can be added to `encoding` later.

## 7. Envelopes, data of many kinds, and function calls

### 7.1 The envelope

Each segment has an envelope. Today the envelope is `{name, size, sha256}`, in the `.meta`
file and in the offer. Version 1 adds optional fields. A receiver ignores a field that it does
not know.

| Field | Meaning | Default |
|-------|---------|---------|
| `name`, `size`, `sha256` | As today | necessary |
| `kind` | `data` or `call` | `data` |
| `media_type` | An IANA media type, for example `text/csv`, `video/mp4`, `image/png`, `audio/wav`, `application/octet-stream` | From the file extension |
| `encoding` | Section 6.5 | `identity` |
| `class` | Section 6.3 | data |
| `created_utc` | When the sender made the segment | The file time |
| `not_before` | Section 6.4 | none |
| `expires_utc` | After this time, each end discards the segment and counts it | none |
| `target` | Section 7.3, for `kind` `call`: the Service that gets the call | necessary for a call |
| `invoke_at` | Section 7.3, for `kind` `call` | none |
| `attachments` | Section 7.3, for `kind` `call` | none |

### 7.2 Data of many kinds

StoreForward moves bytes and does not read them. So binary data, text, images, video, audio
and point clouds all move today. What is missing is a way for the receiver to know the kind.
`media_type` gives that. A codec in the elements layer reads and writes each kind. The text
codec exists. A video codec is planned.

Complex and hierarchical structures come later. The direction is one segment for each leaf,
and one small segment that lists them. This design does not go further.

### 7.3 Function calls

A function call is a segment of `kind` `call`. Its content is one S-expression:

```
 (call FUNCTION_NAME FUNCTION_ARGUMENT_1 ...)
```

The target of the call is not in the S-expression. It is the envelope field `target`
(section 7.1). `target` names a Service at the receiver by name, protocol and tags, in the
form of a `ServiceFilter` (P5). The receiver Actor discovers the Service and publishes
`(FUNCTION_NAME FUNCTION_ARGUMENT_1 ...)` to its `in` topic. Because the call is a segment, it survives a link failure and a
restart at each end.

Rules:

- **One-way.** A call does not return a value (P1). A result comes back as state that the
  caller observes, or as a call in the other direction (candidate principle CP-A).
- **At-least-once.** The segment id is the idempotency token. The receiver keeps the ids that
  it has invoked, for the same period as `done/`. It does not invoke the same id twice.
- **Permitted targets.** The receiver has an allow-list of targets and functions. The default
  is deny all (P12). A call that is not permitted is counted and answered with
  `verified ID rejected_call`.
- **Immediate or scheduled.** With no `invoke_at`, the receiver invokes the call when it is
  verified. With `invoke_at`, the receiver holds it until that time. `expires_utc` bounds how
  late a call can be.
- **Attachments.** An argument that is large is a data segment. The call names it as
  `segment:ID` and lists it in `attachments`. The receiver invokes the call only when all
  attachments are verified.

A new Actor command makes a call: `(send_call ID TARGET CALL)`. It is one-way, as the others
are.

### 7.4 Both directions

Segments move in both directions today. With calls, the same link carries these uses:

| Use | Direction | Kind | Class |
|-----|-----------|------|-------|
| Telemetry and application data | Edge to center | `data` | data |
| Share state of the edge Actors, for a remote Dashboard | Edge to center | `data` | `state` |
| Parameter changes | Center to edge | `call` | `control` |
| Software updates | Center to edge | `data`, then a `call` that installs it | data, then `control` |
| General application calls | Both | `call` | `in` |

A software update is a data segment, verified by its sha256, and then a call to the Service
that installs it. The design of that Service is not in this document.

## 8. States

The sender and receiver states of today stay, with their names. The MVP adds one failure
state for the MQTT transport. After the MVP, version 1 adds three sender states.

| New state | Meaning |
|-----------|---------|
| `failed_mqtt_<detail>` | In the MVP. A failure of the MQTT transport, as `failed_http_<status>` is for HTTP (section 4.5) |
| `held` | After the MVP. The segment waits for `window`, `rate` or `not_before` (section 6.4) |
| `dropped` | After the MVP. The queue policy removed the segment before it was verified (section 6.2) |
| `expired` | After the MVP. `expires_utc` passed before the segment was verified |

The receiver adds `invoked` and `rejected_call` for a segment of `kind` `call`.

The MVP changes no state of the HTTP transport. The diagrams `store-forward-current-states` and
`store-forward-next-states` show the two sets.

## 9. The MQTT Connection

### 9.1 Faults in the Connection of today

These come from a read of `main/message/mqtt.py` and `main/process.py` on master `44612a7`.
Each one is a hypothesis until a test shows it (section 10).

| # | Fault | Effect |
|---|-------|--------|
| C1 | Every publish and subscribe is QoS 0 | A message is lost when the Connection drops, with no sign |
| C2 | A publish while disconnected is discarded, with a log record at DEBUG only | Silent loss. The caller cannot know |
| C3 | The session is clean and the client identifier is random | The MQTT server keeps nothing for the client while it is away |
| C4 | `published` is one flag for all publishes | `wait_published()` can return for another message |
| C5 | The three `wait_*` functions sleep in a loop for up to 2 s. On the MQTT thread they cannot succeed (recorded as a BUG in the header) | Delays, and a known deadlock path |
| C6 | A refused connection, for example a bad password, only logs. The client tries again without end | No state that an operator or a program can see |
| C7 | The address of the MQTT server is resolved once, for the life of the process | A server that moves is never found again |
| C8 | A change of the last will disconnects and connects again | A window in which messages are lost |
| C9 | The result of a subscribe is not checked | A failed subscription looks like silence |
| C10 | The keep-alive is 60 s, with no parameter. No timeout differs for a remote link | A dead link is seen late. A slow link is seen as dead |
| C11 | TLS is `tls_set()` with defaults. It is turned on when a username is present | No CA file, no client certificate, and a surprising switch |
| C12 | One Connection for each process, and one Connection state for each process | No local and remote servers together. No federation |
| C13 | No metrics: connects, disconnects, causes, discarded publishes | A failure cannot be diagnosed after the event |
| C14 | The message handler runs on the MQTT thread and puts messages on a queue with no bound | Memory grows under load (P9) |
| C15 | The dependency is `paho-mqtt` below 2.0 | The old callback interface. No MQTT 5 properties |

### 9.2 The link Connection (MVP)

The MQTT transport does not use the Connection of the process. It has its own class,
`LinkConnectionMQTT`, in the store_forward package. That keeps the MVP small: no framework
code changes, and the transport can be tested alone.

| Property | Design | Fault |
|----------|--------|-------|
| QoS | 1 for every publish and subscribe | C1 |
| Session | Persistent, with a stable client identifier `<namespace>-store_forward-<link_id>-<end>` | C3 |
| Publish while disconnected | Refused with `False`. The caller keeps the message in a bounded queue. Nothing is discarded in silence | C2 |
| Publish confirmation | By message identifier. Each publish has its own record and deadline | C4 |
| Waiting | None. Every result is a callback or an event | C5 |
| Refused connection | A state, `refused_<reason>`, in the share and the log. Back-off continues | C6 |
| Address | Resolved again before each connect | C7 |
| Last will | Set once, at the first connect | C8 |
| Subscriptions | Each one is confirmed. A failure is a state. All are made again on each connect, because a server can lose a session | C9 |
| Keep-alive and timeouts | Parameters in the URL, with defaults for a remote link: keep-alive 30 s, connect timeout 15 s | C10 |
| Reconnect | Back-off with jitter, from 1 s to 60 s | |
| Dead link | If no packet arrives for 1.5 keep-alive periods, the client closes the socket and connects again | C10 |
| TLS | Explicit, section 9.5 | C11 |
| Metrics | Section 11 | C13 |
| Bounds | Every queue has a bound | C14 |

The connection states are `disconnected`, `connecting`, `connected`, `subscribed`,
`refused_<reason>` and `stopped`. The link is usable only in `subscribed`.

### 9.3 Many Connections (after the MVP)

The framework gets named Connections. A process can have many: some local, some remote. This
is necessary for federation.

- A **Connection profile** has a name, a URL and a class: `local` or `remote`. The class sets
  the defaults for keep-alive, timeouts and back-off.
- The default Connection is the one of today. Its name is `default`. Code that does not name a
  Connection gets it. So nothing that exists changes.
- Each Connection has its own state. The Connection state of the process (`ConnectionState`)
  stays the state of the default Connection.
- A Service says which Connection a topic is on. The design of that, and of the Registrar
  across Connections, is federation work and has its own ADR (section 14, ADR-C).
- `LinkConnectionMQTT` becomes the first implementation of the remote class. The Connection of
  the process gets the same corrections, one fault at a time, each with its test.

### 9.4 `AIKO_MQTT_URL`

One URL replaces `AIKO_MQTT_HOST`, `AIKO_MQTT_PORT`, `AIKO_MQTT_TRANSPORT`, `AIKO_USERNAME`,
`AIKO_PASSWORD` and `AIKO_MQTT_TLS`.

```
 mqtt://host[:1883]                          plain TCP
 mqtts://host[:8883]                         TLS
 ws://host[:port]/path   wss://host/path     MQTT over WebSocket
 mqtts://user@host:8883/?keepalive=30&ca_file=/path/ca.pem&password_file=/path/secret
```

| Part | Meaning |
|------|---------|
| Scheme | `mqtt`, `mqtts`, `ws`, `wss`. The scheme alone turns TLS on or off |
| User and password | Optional. `password_file` is better than a password in the URL, because an environment variable is easy to read |
| Query | `keepalive`, `connect_timeout`, `client_id`, `session` (`clean` or `persistent`), `ca_file`, `cert_file`, `key_file`, `tls_insecure`, `password_file` |

Rules:

- `AIKO_MQTT_URL` wins when it is set. The old variables stay and still work.
- The parser is the URL parser of the DataScheme code, so that one syntax holds everywhere.
- A named Connection (section 9.3) takes its URL from `AIKO_MQTT_URL_<NAME>`.
- The MQTT transport takes the same URL form in `--link_url`. In the MVP, that is the only
  place that reads it.
- A log record never shows the password.

A `mqtt://` DataScheme for a DataSource and a DataTarget uses the same URL, with the topic as
the path. It is not necessary for StoreForward and comes later (open question Q4).

### 9.5 MQTTS and TLS

| Option | Meaning |
|--------|---------|
| `ca_file` | The certificate authority that the client trusts. The default is the system store |
| `cert_file`, `key_file` | A client certificate, for an MQTT server that asks for one |
| `tls_insecure` | Do not check the server name. For a test only, and logged as a warning at each connect |

The server name in the certificate is checked by default. The minimum version is TLS 1.2. The
HTTPS transport takes the same options. The MVP has the options in the parser and one test
with a local MQTT server that uses TLS. Operation with TLS in production comes after the MVP.

## 10. Tests and chaos

### 10.1 Layers of test

| Layer | Content | Needs |
|-------|---------|-------|
| Unit | Chunk frame, envelope, URL parser, window, back-off, queue policy | Nothing |
| Conformance | One suite, with the transport as a parameter. Both transports must pass all of it | HTTP: Flask. MQTT: an MQTT server on `127.0.0.1` |
| End to end | Writer Pipeline, two Actors, reader Pipeline, as separate processes | The same |
| Chaos | The end-to-end arrangement with faults injected at random, for hours | The same, and the chaos tools |

The conformance suite starts from the nine end-to-end cases that exist for HTTP:

- No fault.
- The link is down before the send.
- The link drops during an upload.
- Segments arrive out of order.
- The writer crashes.
- The reader crashes.
- A segment is delivered twice.
- The database stops.
- Two links operate at the same time.

Each case runs with three kinds of segment: a text segment, a video segment (MP4) and a file
of random bytes. So the suite proves that text, video and any other file type move on each
transport.

### 10.2 Chaos monkeys

Each monkey injects one class of fault. They can run together.

| Monkey | Faults | Tool |
|--------|--------|------|
| Network | Refuse, reset, drop all packets with no close, delay, limit the rate, close after N bytes | A small TCP proxy in the tests, in Python, between each client and its server. No other software is necessary |
| Process | Kill (`SIGKILL`), stop and continue (`SIGSTOP`, `SIGCONT`), restart: each Actor, each Pipeline | The test harness |
| MQTT | Restart the MQTT server. Restart it with its session store removed. Refuse the password. Refuse a large payload. Deliver a message twice. Deliver messages out of order | A managed mosquitto process, and the proxy for the last two |
| Store | Disk full, a directory that cannot be written, a file removed during a transfer | A small file system image, or permissions |
| Clock | A step forward and back at one end | An offset in the test clock of the transport |

### 10.3 Invariants

A chaos run ends with a quiet period and then checks these. Each one failing is a defect.

1. Every segment that a writer made is applied at the reader exactly once in effect. The
   only exception is a counted loss state (`dropped`, `expired`) that the policy permits.
2. The segments of one writer are applied in sequence order.
3. No file is in the inbox with a wrong sha256.
4. Every queue and directory is inside its bound.
5. No process stopped, and no thread is blocked.
6. The link state and the metrics agree with what the monkeys did.

A run records its random seed, so that a failure can be made again.

### 10.4 Gates

| Gate | Content |
|------|---------|
| MVP | Unit tests. The conformance suite on both transports. The network, process and MQTT monkeys for one hour with no invariant failure |
| After the MVP | All monkeys. A run of 24 hours. A run across a real WAN link. Runs on Linux, macOS and Windows |

The MVP gate runs with arrangement A of section 4.4: one MQTT server, which both senders use,
and an edge end that opens outbound connections only. It also runs with arrangement B.
Arrangement C is in the gate after the MVP.

No document claims that StoreForward is robust beyond what the last gate showed (P13,
proposed).

## 11. Telemetry, logs and the Dashboard plug-in

**Share items.** The items of today stay. These are new:

| Item | Content | MVP |
|------|---------|-----|
| `transport` | `http`, `https`, `mqtt` or `mqtts` | yes |
| `link_url` | The URL, with no password | yes |
| `connection` | The state of section 9.2 | yes |
| `connection_cause`, `connection_changed_utc` | One token and the time | yes |
| `metrics.connects`, `metrics.disconnects`, `metrics.refused` | Counters | yes |
| `metrics.publish_refused`, `metrics.publish_timeouts` | Counters | yes |
| `metrics.chunks_sent`, `metrics.chunks_duplicate`, `metrics.rewinds` | Counters | yes |
| `link.rtt_ms` | The time from a chunk to its `progress` | yes |
| `rate.sent_bps`, `rate.received_bps` | Bytes for each second, over the last minute | no |
| `custody`, `queue.size`, `queue.policy`, `queue.dropped` | Section 6 | no |
| `held`, `expired`, `calls.invoked`, `calls.rejected` | Sections 6.4 and 7 | no |

Every value is one token, as today.

**Logs.** Each change of link state, connection state and segment state is one log record at
INFO, with the cause token. A new option `--log_file` writes the log to a file with rotation
by size. An edge host with no local MQTT server has no other record of a failure.

**A status command.** `aiko_store_forward status --outbox DIR` prints the queue and the last
state. It reads a small status file, `.store_forward_status.json` in the outbox, that the
Actor writes at every scan. The outbox watcher ignores names that start with a dot. The command
works with no MQTT server and no Dashboard.

**The Dashboard plug-in.** A page for the protocol of the Actor, in a plug-in module that
ships with the package:

```
 StoreForward: store_forward_host1          role edge    transport mqtts
 Link: up since 2026-11-26T01:02:03Z        cause peer_present     rtt 85 ms
 Connection: subscribed   connects 3   disconnects 2   refused 0
 Queue: depth 4   oldest 62 s   bytes 1.2 MiB   alert false
 ─────────────────────────────────────────────────────────────────────
 Segment              State        Progress          Rate
 host1_..._000017     sending      3.1/4.3 MiB       210 KiB/s
 host1_..._000018     queued
 ─────────────────────────────────────────────────────────────────────
 Metrics: sent 81 MiB   resumes 2   retries 0   failures 0   rewinds 1
 ─────────────────────────────────────────────────────────────────────
 Log tail ...
```

The MVP page is this page with the items marked "yes". A Dashboard needs an MQTT server that
it can reach, so the page is for a host that has a local MQTT server (P13, proposed: local
servers are for visibility).

## 12. Security

| Subject | Design |
|---------|--------|
| Peer commands | Only the abstract methods of the Interface, as today (P12) |
| Calls | Allow-list of targets and functions, default deny (section 7.3) |
| Names and paths | The validation of today: id, name, sha256, and a path that stays in its directory |
| MQTT topics | An MQTT server with access control must limit each end to the topics of its own links. The design of the access rules is deployment work |
| Secrets | `password_file`, and no password in a log record |
| TLS | Section 9.5 |

The link protocol does not authenticate the peer by itself. On MQTT, the MQTT server does it.
On HTTP, TLS and the network do it. Signed segments are a later subject.

## 13. The MVP and what comes after

**The MVP is the MQTT transport at parity with the HTTP transport.**

| In the MVP | After the MVP |
|------------|---------------|
| The link protocol, written down, version 1 with the envelope of today | The envelope fields of section 7.1 |
| `store_forward_mqtt.py`: segments in both directions, resume, sha256, commands, cancel, link state | Function calls (section 7) |
| `LinkConnectionMQTT` with all of section 9.2 | Many Connections, the framework Connection corrections (section 9.3) |
| `--link_url` with `mqtt://` and `mqtts://` parsed | `AIKO_MQTT_URL` in the framework, the `mqtt://` DataScheme |
| The conformance suite on both transports | Store policy: custody modes, `queue_size`, order, schedule, transport compression (section 6) |
| The network, process and MQTT monkeys, one hour | All monkeys, 24 hours, a real WAN link, three operating systems |
| The share items marked "yes", `--log_file`, the status command, the basic plug-in page | The full plug-in page, share state carried to a remote Dashboard |
| The three current diagrams and the three next diagrams | The diagrams made again from the code |

The HTTP transport does not change in the MVP. An application that uses it today, for video
segments or for any other file, works with no change. The MVP gate proves that with a video
application of today on both transports (section 2).

## 14. Constitution and ADR register

This design touches the constitution. The table is the record. Each ADR takes its number from
the registry when it is written, so the table uses letters.

| Item | Change | When | State |
|------|--------|------|-------|
| ADR-029 and P13 | Exists on the branch `ai_/edge-links-store-forward-principle`. This design depends on it. One sentence to add: an MQTT server at a remote place is permitted as a StoreForward transport, because custody stays on disk at the edge | Before the MVP | Committed, not merged |
| ADR-A | The StoreForward link protocol: seven steps, the same SPI, sequences and states on every transport, the conformance suite as the proof | Before the MVP code | To write |
| ADR-B | Bulk data over MQTT for StoreForward: a separate link Connection, a `data` topic, a chunk bound and a window. Amends the statement in `concepts/store_forward.md` and the draft of CP-F | Before the MVP code | To write |
| ADR-C | Named MQTT Connections and `AIKO_MQTT_URL`. Touches P5 (discovery), `concepts/connection.md` and the specification of the Connection state | After the MVP | To write |
| ADR-D | Store custody and queue policy, with `queue_size = 0` as an explicit at-most-once mode. Touches P1 (delivery semantics), P9 (bounds) and the P13 exception | After the MVP | To write |
| ADR-E | Function calls over StoreForward: idempotency by segment id, allow-list, scheduled invocation. Touches P3, P12, CP-A and DA-5 | After the MVP | To write |
| DA-4 | The window of section 4.2 is flow control in a protocol. Record it as evidence for DA-4 | With ADR-A | To record |
| DA-6 | This design is the first half of DA-6. Remote Streams over StoreForward stay deferred | With ADR-A | To record |
| e_06 Testing Strategy | A section on chaos tests and invariants. ADR-012 to ADR-016 are claimed there | With the chaos tools | To write |
| s_03 Self-Awareness Telemetry | The names of the new share items and metrics agree with it | With the telemetry work | To check |
| `concepts/store_forward.md` | Transports, the link protocol, the limitations and the roadmap | With each phase | To update |
| `concepts/connection.md`, `concepts/message.md` | The faults of section 9.1 as known limitations, then the corrections | After the MVP | To update |
| `constitution/log.md` | One entry for each change above | With each change | Continuous |

The design and plan documents are in `documentation/design/store_forward/` for now. The public
constitution has no free number for a specification. The lead assigns one if these documents
move there (open question Q2).

## 15. Open questions for the lead

| # | Question | Proposal |
|---|----------|----------|
| Q1 | Rename the seam from `StoreForwardMessage` to `StoreForwardTransport`? | Keep the class name. Say "transport" in documents |
| Q2 | Where do this design and its plan live? | `documentation/design/store_forward/` until the lead assigns constitution numbers |
| Q3 | Where is the link MQTT server in the first deployment? | Answered by the lead, 2026-11-26: one MQTT server in the cloud, which both senders use, is necessary in the MVP. A server at each place is also supported (section 4.4) |
| Q4 | Is a `mqtt://` DataScheme for elements wanted in this work? | Later. `AIKO_MQTT_URL` and `--link_url` first |
| Q5 | One center Actor for each link (as today), or one for many links? | One for each link in the MVP. Many links later, with a wildcard subscription |
| Q6 | The default chunk size for MQTT? | 64 KiB, the same as HTTP, with a parameter |
| Q7 | Move to `paho-mqtt` 2 in this work? | After the MVP, with ADR-C. The MVP works with the version of today |
| Q8 | Is the default queue policy still "no limit, with an alert"? | Yes. A loss must be a choice |

---
title: SendStoreForward, the outbox sender in a Pipeline
description: SendStoreForward — a PipelineElement that sends a StoreForward
  outbox from inside a Pipeline, over MQTT, HTTP or an in-process null
  link, with no SegmentStoreForward Actor
type: concept
audience: [developers, end-users]
status: work-in-progress
ste: adapted
source:
  - src/aiko_services/elements/media/store_forward_send.py
  - src/aiko_services/main/store_forward/store_forward_sender.py
  - src/aiko_services/main/store_forward/store_forward_mqtt.py
  - src/aiko_services/main/store_forward/link_connection_mqtt.py
  - src/aiko_services/main/store_forward/link_connection_null.py
related: [pipeline_element, store_forward, store_forward_base,
  scheme_store_forward, share]
version: "0.8-dev"
last_updated: 2026-12-18
---

# SendStoreForward, the outbox sender in a Pipeline

## Overview

**`SendStoreForward`** sends the segments that a writer element, for
example `TextWriteStoreForward`, puts in an outbox.  It runs inside the
Pipeline of the writer.  Thus a host needs no SegmentStoreForward Actor
and no second process.  It is the head of a first sub-graph that refers
to the head of the application graph:

```json
"graph": ["(SendStoreForward ReadCSVFile)",
          "(ReadCSVFile TextWriteStoreForward CommitCSVOffsets)"]
```

The default Stream calls `start_stream()` on `SendStoreForward` first.
`start_stream()` starts a thread that sends the outbox.  `process_frame()`
passes each Frame on with no change.  `stop_stream()` stops the thread.

## Transports

| `transport` | `link_url` | `store_state` | The receiving end |
|---|---|---|---|
| `mqtt` (default) | `mqtt://[USER@]HOST[:PORT][/?password_file=PATH&keepalive=S&connect_timeout=S]` | `producer` | `ReadStoreForward` with `store_state: producer` ([store_forward_base](store_forward_base.md)) |
| `null` | `null://HUB_NAME` | `producer` | An in-process hub, for tests |
| `http` | `http://HOST:PORT` | `both` | A server SegmentStoreForward Actor |

The `link_url` scheme must agree with `transport`.  Otherwise
`start_stream()` returns `StreamEvent.ERROR`.

**MQTT.** The element has its own MQTT connection to the link server.
This connection is not the MQTT connection of the Aiko Services process.
Thus a host with no local MQTT server sends its outbox, and its logs go
to the console.  Each segment is one QoS 1 message ...

```
NAMESPACE/store_forward/LINK_ID/segment   (segment PROTOCOL ID NAME SIZE SHA256)\n<bytes>
NAMESPACE/store_forward/LINK_ID/answer    (acknowledge PROTOCOL ID SHA256 okay)
                                          (acknowledge PROTOCOL ID SHA256 fail REASON)
```

PROTOCOL is `store_forward:0`.  REASON is one of `protocol`, `size`,
`sha256`, `decode`, `busy` or `timeout`.

## Parameters

| Parameter | Default | Meaning |
|---|---|---|
| `outbox` | (must have) | The directory that the writer fills |
| `transport` | `mqtt` | `mqtt`, `null` or `http` |
| `link_url` | (must have) | See *Transports* |
| `link_id` | (must have, for `mqtt` and `null`) | The link name in the topics |
| `store_state` | `producer` (`both` for `http`) | `producer`: the sender keeps each segment until the answer `okay` |
| `ordered` | `true` | With `producer`: one segment in flight, in name order.  A failed segment blocks the next ones |
| `grace_time` | 180 | Seconds for an answer after `offered`.  Then `failed_timeout` and a resend |
| `outbox_period` | 2.0 | Seconds between outbox scans |
| `retry_backoff_max` | 3600 | Seconds, the upper limit of the back-off.  The back-off starts at 60 s and doubles |
| `sent_max_age` | 0 | Seconds that a segment stays in `.sent/`.  0: for ever |
| `queue_alert_s` | 3600 | Seconds before `queue.alert` rises.  0: off |
| `max_payload` | 1900000 | Bytes, the largest MQTT message.  A larger segment gets `failed_size` and moves to `.rejected/` |
| `inbox` | (must have, for `http`) | The inbox directory of the HTTP client |

**`max_payload`.** mosquitto 2.1 closes a connection that sends a
packet larger than its `max_packet_size`, default 2,000,000 bytes.  To
send larger segments, set `max_packet_size` on the MQTT server and
`max_payload` on the element to agree, and keep the writer
`max_segment_bytes` below `max_payload`.  A segment above `max_payload`
moves to `OUTBOX/.rejected/` with an ERROR log, and the next segment
goes.  See
[large_segments_mqtt.md](../../design/store_forward/large_segments_mqtt.md)
for the configuration of 10 MB segments.

## States and events

Each segment has the states of the SegmentStoreForward Actor, from the
same `StoreForwardSender` class: `queued`, `hashing`, `sending`,
`offered`, `acked`, and on failure `failed_link`, `failed_timeout`,
`failed_size`, `failed_protocol` or `failed_<REASON>`.  A failed segment
stays in the outbox and is sent again with a new id after the back-off.
An `okay` that arrives late, for an earlier send of the same segment, is
accepted.  A `fail` that arrives late is ignored.

## Shared state and logs

The share has `link` (`up@UTC` or `down@UTC`), `link_cause`,
`last_error`, `queue.depth`, `queue.oldest_s`, `queue.bytes`,
`queue.alert`, `store_forwards.ID` and `metrics.*`.  With no MQTT
connection for the process, the share is not visible remotely.  Then
the log gives the same information: each state change, link up and
down, and a WARNING when `queue.alert` rises.

## Threads and faults

The transport calls back on its own threads.  Those callbacks only put
an item on a bounded queue.  The element thread takes each item and runs
the sender, so the sender has one thread.  Each share update goes to the
event loop.  The thread catches and logs each exception, waits 1 s, and
continues.  It never stops the Stream.

## Tests

- `tests/unit/test_store_forward_null.py`: the null transport.
- `tests/integration/test_store_forward_mqtt.py`: mosquitto and the
  network chaos monkey.
- `tests/subsystem/test_send_store_forward.py`: the element at the head
  of a Pipeline.

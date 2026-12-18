# Large segments over MQTT: how to configure mosquitto and StoreForward

**Status:** Configuration guide for the StoreForward MVP plan Phase Y3,
2026-12-18.

**Summary.** Over MQTT, each StoreForward segment is one message. The
defaults send a segment of up to 1,900,000 bytes. To send larger
segments, for example a CSV file of 10 MB as one segment, change three
values so that they agree: `max_packet_size` on the MQTT server,
`max_payload` on `SendStoreForward`, and `max_segment_bytes` on the writer.
A segment that is larger than `max_payload` is not sent. It moves to
`.rejected/` under the outbox, with an ERROR log.

| Value | Where | Default | For segments up to 10 MB |
|---|---|---|---|
| `max_packet_size` | `mosquitto.conf` of the link server | 2,000,000 B (mosquitto 2.1) | `16777216` (16 MiB) |
| `max_payload` | `SendStoreForward` parameter | 1,900,000 B | `16000000` |
| `max_segment_bytes` | `TextWriteStoreForward` parameter | 33,554,432 B | `15000000` |

Tested: a 10 MB segment through mosquitto 2.1 with `max_packet_size`
16 MiB (`tests/integration/test_store_forward_mqtt.py`,
`test_a_10_mb_file_over_mqtt`).

## 1. Why each value

**`max_packet_size` (mosquitto).** mosquitto closes the connection of a
client that sends a packet larger than this value. Measured with
mosquitto 2.1.4 and its defaults: a payload of 1,999,968 B passes, and a
payload of 2,000,021 B disconnects the client ("oversize packet" in the
server log). The limit applies to the whole packet: the topic, the
header and the payload. It applies in the two directions, so the
subscriber at the receiving end gets the same limit from the same server.

**`max_payload` (sender).** The sender does not publish a message that is
larger than this value, because the server would close the link
connection. Thus one large segment cannot disconnect the link again and
again. The value includes the segment header and the topic. Set it at
least 64 KiB below `max_packet_size`.

**`max_segment_bytes` (writer).** The writer splits a text that is larger
than this value at line boundaries, into consecutive segments. The value
is the size before compression. With `compress: gzip`, the segment on the
link is smaller, so a value below `max_payload` makes sure that no segment
is rejected. A smaller value gives more segments for one file, and the
receiving end then writes one file in more than one transaction.

## 2. Configure the link server

Add the limit to the configuration of the MQTT server that the link uses:

```
# mosquitto.conf
listener 1883
max_packet_size 16777216
```

Restart mosquitto. Check that the server log has no "oversize packet"
line after the first large segment.

A cloud MQTT service has its own limit. Find its largest message size,
and set `max_payload` below it.

## 3. Configure the Pipeline

In the PipelineDefinition, set the parameters of the two elements:

```json
{ "name": "SendStoreForward",
  "parameters": { "transport": "mqtt", "max_payload": 16000000, ... } },
{ "name": "TextWriteStoreForward",
  "parameters": { "compress": "gzip", "max_segment_bytes": 15000000, ... } }
```

Or on the command line:

```bash
aiko_pipeline create DEFINITION.json -p SendStoreForward.max_payload 16000000 -p TextWriteStoreForward.max_segment_bytes 15000000
```

## 4. Memory and time

- The sender reads the whole segment into memory, and keeps it until the
  server confirms the publish (PUBACK). The receiving end (Y4) also holds
  one whole segment. For 10 MB segments, allow 20 MB to 30 MB for each
  end, because paho-mqtt 1.6.1 makes one more copy of the packet.
- With `ordered`, one segment is in flight at a time. A large segment over
  a slow link delays the next segments.
- Not tested yet: a large publish over a slow link, and its effect on the
  MQTT keepalive. Plan Phase Y6 tests this with the network chaos monkey.

## 5. A rejected segment

A segment above `max_payload` gets the state `failed_size` with the
detail `max_payload`. It moves to `OUTBOX/.rejected/`, and the next
segment goes. The log has an ERROR line:

```
store_forward ID NAME: failed_size max_payload: moved to .rejected/, not sent again
```

The share item `metrics.rejected_segments` counts these segments. To send
a rejected segment, increase the limits (sections 2 and 3), and then move
the file from `.rejected/` back to the outbox.

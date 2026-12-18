# Check of the process MQTT connection: fault hypotheses C1, C2, C5, C6, C9, C14

**Status:** Results of the StoreForward MVP plan task Y2.4, 2026-12-18.

**Summary.** Five of the six hypotheses are real faults of
`main/message/mqtt.py`. The deadlock path of C5 is not real any more, and
C14 is different from its description. The MVP needs no fix of
`mqtt.py` (task Y2.5): the StoreForward data does not use the process
connection. The link has its own connection, `LinkConnectionMQTT`
(`main/store_forward/link_connection_mqtt.py`), which does not have these
faults. The fixes stay in Phase X6.

## 1. Method

The hypotheses come from the StoreForward transports design, section 9.1
(branch `ai_/store-forward-transports-design`). The tests are in
`src/aiko_services/tests/integration/test_mqtt_fault_hypotheses.py`. They
use a real `mosquitto` 2 server on a local port. Each test states the
correct behavior. A test for a real fault is marked
`xfail(strict=True)`, so it fails when the fault is fixed, and the mark must
then be removed. The test steps are in `mqtt_connection_fault_testing.md`.
The assertion messages below come from a run with
`--runxfail`. Versions: paho-mqtt 1.6.1, MQTT 3.1.1, Python 3.12 and 3.14.

## 2. Results

| # | Hypothesis | Result | Evidence |
|---|------------|--------|----------|
| C1 | Every publish and subscribe is QoS 0 | Real | An observer that subscribes with QoS 1 receives QoS 0. A subscription of `mqtt.py` receives a QoS 1 publish as QoS 0 |
| C2 | A publish while disconnected is lost, with a DEBUG record only | Real | `publish()` returns `None`, and no record at INFO or above names the topic |
| C5 | The `wait_*` functions sleep for up to 2 s, and can deadlock on the MQTT thread | Partly real | `publish(wait=True)` of 16 MiB to a server that reads nothing blocks the caller for 3.0 s. The deadlock path is not real: `process.py` puts each message on the event queue, so the Registrar calls `set_last_will_and_testament()` on the event loop, not on the MQTT thread. That change completes in less than 2 s. The BUG note in the header of `mqtt.py` was stale, and Y2 corrects it |
| C6 | A refused connection only logs, and retries without end | Real | With a wrong password, the state handler sees only `DISCONNECTED` in 3 s, and the client retries |
| C9 | The result of a subscribe is not checked | Real, by the code | `mqtt.py` sets no `on_subscribe`. mosquitto 2 with MQTT 3.1.1 does not refuse a subscription that its ACL denies: it grants it, then delivers nothing. So a refusal cannot be produced with mosquitto, and a denied subscription looks like silence to every client |
| C14 | The message handler runs on the MQTT thread and fills a queue with no bound | Different, by the code | The handler of `process.py` runs on the event loop. The MQTT thread only puts each message on `event.event_queue`, a `queue.Queue()` with no bound. Each `Mailbox` queue also has no bound, only a high-water warning. So memory can grow under load (P9) |

## 3. Effect on the MVP (task Y2.5)

The rule (lead, 2026-12-18): fix a fault that can stop, block or lose data
on the farm or the cloud Pipeline in the Y6 cases.

- **The data does not use `mqtt.py`.** Both ends send the segments and the
  answers on `LinkConnectionMQTT`, with QoS 1 and a callback for each
  message. C1 and C2 do not apply to it.
- **The farm.** The process connection has no MQTT server (plan section 3,
  Y3.6). `publish()` then returns at once (C2): the share and the log
  records over MQTT are lost, and the log file and the console keep them.
  The C5 wait occurs only in `_disconnect()`, at a last will change or at
  the end of the process.
- **The cloud.** The process connection carries the control messages, the
  share and the log records, not the data. C6 and C9 affect what an
  operator can see, not the data.
- **C14.** The link delivers each message to the StoreForward Actor. The
  sender has at most `queue_size` messages without a PUBACK (default 16),
  so the link does not fill a queue with no bound.

Result: no `mqtt.py` fault can stop, block or lose data in the Y6 cases. Y2.5
has no code change. Y3.6 checks the farm with no local MQTT server.

## 4. Points for the later phases

- **ACL (Y8).** A subscription that the MQTT server ACL denies looks the same
  as a subscription with no messages, for `LinkConnectionMQTT` too. The
  deployment must check that the ACL of each link user permits its topics.
  A wrong ACL leaves the files on the farm, with no answer: no data is lost.
- **Phase X6.** Fix C1, C2, C5, C6, C9 and C14 one at a time, each with its
  test (the `xfail` tests above). The stale BUG note in the header of
  `mqtt.py` is corrected in Y2.

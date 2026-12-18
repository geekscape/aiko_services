# Test guide: the StoreForward link connection and the mqtt.py fault check

**Status:** Test procedure for the StoreForward MVP plan Phase Y2, 2026-12-18.

**Summary.** These steps test the Y2 work: the StoreForward link connection
`LinkConnectionMQTT` (`main/store_forward/link_connection_mqtt.py`) and the
fault hypotheses of the process MQTT connection (`main/message/mqtt.py`).
The tests start their own `mosquitto` servers on free local ports. A full
run takes less than 2 minutes. The results of the fault check are in
`mqtt_connection_fault_check.md`, in this directory.

| Step | Tests | Expected result |
|------|-------|-----------------|
| 2 | The link connection (Y2.1 to Y2.3) | 24 passed |
| 3 | The `mqtt.py` fault hypotheses (Y2.4) | 1 passed, 6 xfailed |
| 4 | No regressions | All pass, with the known skips and xfails |
| 5 | Optional: a link fault by hand | The link state follows each fault |

## 1. Set up

**Requirements:**

- A Python virtual environment with Aiko Services and its test dependencies
  (`paho-mqtt` 1.6, `pytest`). Python 3.12 and 3.14 are tested.
- `mosquitto` and `mosquitto_passwd`. On macOS: `brew install mosquitto`.
  The tests find them on the `PATH`, or in `/opt/homebrew/sbin`,
  `/usr/local/sbin` and `/usr/sbin`. A `mosquitto` on port 1883 can stay
  in operation: the tests do not use that port.

**Important:** set `PYTHONPATH=src` in each terminal that you use. A virtual
environment often has Aiko Services installed in editable mode from a
different checkout. Without `PYTHONPATH=src`, the tests run that code, not
the code of this branch. The result is a test of the wrong code, or
`ModuleNotFoundError: No module named
'aiko_services.main.store_forward.link_connection_mqtt'`.

1. Go to the root of the repository or the worktree that has the Y2 branch:

   ```bash
   cd PATH_TO_THE_Y2_WORKTREE
   ```

2. Make sure that the branch is correct:

   ```bash
   git branch --show-current
   ```

3. Activate the virtual environment:

   ```bash
   source PATH_TO_THE_VENV/bin/activate
   ```

4. Use the code of this branch, and a test namespace:

   ```bash
   export PYTHONPATH=src AIKO_NAMESPACE=aikotest
   ```

5. Make sure that Python imports the code of this branch. The path that
   this command shows must be in the directory of step 1:

   ```bash
   python -c 'import aiko_services.main.store_forward.link_connection_mqtt as m; print(m.__file__)'
   ```

## 2. Test the link connection (Y2.1 to Y2.3)

The unit tests examine the URL parser. The integration tests connect the
link to `mosquitto` through the network chaos monkey
(`tests/chaos/network_chaos_monkey.py`), which injects the faults.

- Network faults: server down at the start (`hardfail`), server not
  reachable (`blackhole`), server not reachable while connected, and
  connections dropped during publishes (`drop_midstream`).
- Server faults: server restart, and password refused.
- Use faults: publish while disconnected, a full queue, a host name that
  does not resolve, and a start after a stop.

1. Run the tests. Expected result: 24 passed, in about 15 s:

   ```bash
   pytest -p no:cacheprovider -v src/aiko_services/tests/unit/test_link_connection_mqtt_url.py src/aiko_services/tests/integration/test_link_connection_mqtt.py
   ```

2. Run the tests 5 times, to find faults that occur only with some timing.
   Each line must show `24 passed`:

   ```bash
   for i in 1 2 3 4 5; do pytest -p no:cacheprovider -q src/aiko_services/tests/unit/test_link_connection_mqtt_url.py src/aiko_services/tests/integration/test_link_connection_mqtt.py | tail -1; done
   ```

## 3. Test the mqtt.py fault hypotheses (Y2.4)

Each test states the correct behavior. A test for a real fault has the mark
`xfail(strict=True)`. When a person fixes the fault, the test passes, pytest
shows the XPASS as a failure, and the mark must then be removed.

1. Run the tests. Expected result: 1 passed and 6 xfailed. The test that
   passes shows that the C5 deadlock path does not occur:

   ```bash
   pytest -p no:cacheprovider -v src/aiko_services/tests/integration/test_mqtt_fault_hypotheses.py
   ```

2. Show the cause of each failure. With `--runxfail`, the expected result is
   6 failed and 1 passed. Each assertion message must agree with the fault
   that the test name gives, for example `the caller waited 3.0 s` for C5:

   ```bash
   pytest -p no:cacheprovider -q --runxfail src/aiko_services/tests/integration/test_mqtt_fault_hypotheses.py 2>&1 | grep -E "^E  |passed|failed"
   ```

## 4. Make sure that there are no regressions

Run the unit tests, the Y2 tests and the existing MQTT reconnect test.
Expected result: all pass. With Python 3.14 on 2026-12-18, the result was
1810 passed, 11 skipped and 12 xfailed. A different Python version or
different optional packages can change the number of skipped tests:

```bash
pytest -p no:cacheprovider -q src/aiko_services/tests/unit src/aiko_services/tests/integration/test_link_connection_mqtt.py src/aiko_services/tests/integration/test_mqtt_fault_hypotheses.py src/aiko_services/tests/integration/test_mqtt_reconnect.py
```

## 5. Optional: a link fault by hand

This step shows the link state while you make the faults. Use 3 terminals.
In each terminal, do steps 1 to 4 of section 1.

1. Terminal 1: start a test MQTT server on port 18830:

   ```bash
   mosquitto -p 18830
   ```

2. Terminal 2: start the chaos monkey, a proxy from port 19830 to port 18830:

   ```bash
   python src/aiko_services/tests/chaos/network_chaos_monkey.py serve --behavior proxy --host 127.0.0.1 --frontend_port 19830 --backend_port 18830
   ```

3. Terminal 3: start a link through the proxy. The link shows each state
   change, and its status every 2 s:

   ```bash
   python -c '
   import logging, time
   from aiko_services.main.store_forward.link_connection_mqtt import LinkConnectionMQTT
   logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
   link = LinkConnectionMQTT("mqtt://127.0.0.1:19830/?keepalive=2&connect_timeout=2", "demo", topics=["demo/answer"], backoff_maximum=5)
   link.connection.add_handler(lambda c, s: print("STATE", s, link.reason))
   link.start()
   while True: time.sleep(2); print(link.status())
   '
   ```

   Expected result: `STATE NONE disconnected` (the initial state), then
   `STATE TRANSPORT None`. A `STATE` line shows each change of state. The
   log lines and the status lines show the reason while the link is not
   connected.

4. Make the faults, and examine terminal 3:

   | Fault | Action | Expected result in terminal 3 |
   |-------|--------|-------------------------------|
   | Server stops | Ctrl-C in terminal 1 | `STATE NONE disconnected`. Then a connect at intervals of 1 s to 5 s, and the reason `tcp` in the log and the status |
   | Server starts again | Do step 1 again | `STATE TRANSPORT None` |
   | Proxy stops (`hardfail`) | Ctrl-C in terminal 2 | `STATE NONE disconnected`, then `TCP connect failed` and the reason `tcp` in the log |
   | Proxy starts again | Do step 2 again | `STATE TRANSPORT None` |
   | Server not reachable (`blackhole`) | Ctrl-C in terminal 2, then do step 2 with `--behavior sink` | The reason `timeout` in the log and the status, at each connect |

5. Stop each process with Ctrl-C. Expected result in terminal 3: no
   traceback other than `KeyboardInterrupt`.

## 6. Examine the changes

Show the commits and files of the Y2 branch:

```bash
git log --stat origin/master..HEAD
```

Read the results of the fault check in `mqtt_connection_fault_check.md`.

## 7. Troubleshooting

| Symptom | Cause | Action |
|---------|-------|--------|
| `ModuleNotFoundError: ... link_connection_mqtt` | `PYTHONPATH` is not set, or the terminal is not in the worktree of the Y2 branch | Do section 1 again in that terminal |
| All tests show `skipped` | `mosquitto` is not found | Install it, or add its directory to the `PATH` |
| `test_password_refused_then_accepted` is skipped | `mosquitto_passwd` is not found | Install it with `mosquitto` |
| In section 5, `serve` fails with an error about the address | A different process uses port 18830 or 19830 | Stop that process, or use different ports in all 3 terminals |

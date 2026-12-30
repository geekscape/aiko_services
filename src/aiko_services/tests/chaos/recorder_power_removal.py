#!/usr/bin/env python3
#
# Aiko Services tests: remove the power of a host while its Recorder writes
# ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
# In each round, a Recorder on the host stores log records.  The host sends
# each confirmed record to this computer.  A person removes the power, and
# supplies it again.  Each record that this computer received must then be in
# the store of the host.
#
# The host needs "mosquitto", this source code and its Python environment.
# The MQTT server is a private one, on 127.0.0.1 of the host.  The store must
# be a new directory on the disk to test, such as an SD card.
#
# Usage
# ~~~~~
# recorder_power_removal.py control --host USER@HOST --python PYTHON
#     --source SOURCE --store STORE [--rounds 20]
#
#   PYTHON  pathname of the Python interpreter, on the host
#   SOURCE  pathname of the "src" directory, on the host
#   STORE   pathname of the store, on the host
#
# With no "--host", the host is this computer, and SIGKILL to the processes
# of the test replaces the removal of the power.  This tests the script only.
#
# "run" and "check" are the parts that "control" starts on the host.

import argparse
import json
import os
from pathlib import Path
import random
import re
import shlex
import signal
import subprocess
import sys
import tempfile
import threading
import time

from aiko_services.tests.integration.mqtt_server import MqttServer
from aiko_services.tests.integration.test_recorder_abrupt_stop import (
    LOAD, check_store, start_recorder)

FILE_SIZE = 256 * 1024           # small, so that files close often
RATE = "500"                     # records each second
RE_CONFIRMED = re.compile(r"\d+ [0-9a-f]{8} \S+ x*")
SSH = ("ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5",
       "-o", "ServerAliveInterval=1", "-o", "ServerAliveCountMax=3")

# On the host -------------------------------------------------------------- #

def run(store):
    """Store records, and show each confirmed one, until the host stops"""

    with MqttServer() as server:
        confirmed = server.directory / "confirmed"
        os.mkfifo(confirmed)
        recorder = start_recorder(server, store, FILE_SIZE,
            "--write_period", "0.2", "--storage_free", "1")
        server.start("-c", LOAD, RATE)
        with open(confirmed, encoding="utf-8") as lines:
            for line in lines:
                sys.stdout.write(line)
                sys.stdout.flush()
        sys.exit(f"The Recorder stopped:\n{server.output(recorder)}")

def check(store):
    with MqttServer() as server:
        print(json.dumps(check_store(server, store, sys.stdin.read())))

# On this computer --------------------------------------------------------- #

def command(arguments, name):
    words = [arguments.python, str(Path(arguments.source) /
        "aiko_services/tests/chaos/recorder_power_removal.py"),
        name, "--store", arguments.store]
    if not arguments.host:
        return ["env", f"PYTHONPATH={arguments.source}", *words]
    return [*SSH, arguments.host, shlex.join(
        ["env", f"PYTHONPATH={arguments.source}", *words])]

def wait_for_host(arguments):
    while arguments.host and subprocess.run(
        [*SSH, arguments.host, "true"], stdin=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL).returncode != 0:
        time.sleep(1.0)

def one_round(arguments, records):
    """Add the confirmed records to the file "records", until the host
    stops.  The number of records"""

    process = subprocess.Popen(command(arguments, "run"),
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, text=True,
        start_new_session=True)
    if not arguments.host:
        timer = threading.Timer(random.uniform(3.0, 6.0), os.killpg,
            (process.pid, signal.SIGKILL))
        timer.start()
    count = 0
    with open(records, "a", encoding="utf-8") as output:
        for line in process.stdout:
            if line.endswith("\n") and RE_CONFIRMED.fullmatch(line[:-1]):
                output.write(line)
                count += 1
                if count == 1 and arguments.host:
                    print("  Records arrive.  Remove the power at any time, "
                          "wait 5 s, and supply it again", flush=True)
    process.wait()
    return count

def control(arguments):
    records = Path(tempfile.mkdtemp(prefix="recorder_power_")) / "confirmed"
    records.touch()
    print(f"Confirmed records: {records}")
    is_correct = True
    for number in range(1, arguments.rounds + 1):
        print(f"Round {number} of {arguments.rounds}", flush=True)
        wait_for_host(arguments)
        count = one_round(arguments, records)
        if count == 0:
            sys.exit("No record arrived: this round tested nothing")
        print("  The host stopped.  Wait for it", flush=True)
        wait_for_host(arguments)
        with open(records, encoding="utf-8") as lines:
            result = subprocess.run(command(arguments, "check"), stdin=lines,
                stdout=subprocess.PIPE, text=True)
        if result.returncode != 0:
            sys.exit("The check failed")
        report = json.loads(result.stdout.splitlines()[-1])
        print(f"  {count} records.  {json.dumps(report)}", flush=True)
        is_correct &= report["lost"] == report["wrong"] == 0
    print("PASS: each confirmed record is in the store" if is_correct
          else "FAIL: a confirmed record is lost or wrong")
    return 0 if is_correct else 1

def main():
    parser = argparse.ArgumentParser(
        description="Remove the power of a host while its Recorder writes")
    parser.add_argument("command", choices=["control", "run", "check"])
    parser.add_argument("--store", required=True, help="new directory")
    parser.add_argument("--host", help="USER@HOST.  Default: this computer, "
        "with SIGKILL and no removal of power")
    parser.add_argument("--python", default=sys.executable)
    parser.add_argument("--source", default=str(Path(__file__).parents[3]))
    parser.add_argument("--rounds", type=int, default=20)
    arguments = parser.parse_args()
    if arguments.command == "control":
        return control(arguments)
    {"run": run, "check": check}[arguments.command](arguments.store)
    return 0

if __name__ == "__main__":
    sys.exit(main())

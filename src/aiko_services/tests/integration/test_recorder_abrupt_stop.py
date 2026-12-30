# Aiko Services tests: abrupt stops of the Recorder
# ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
# The Recorder is killed at random times while log records arrive.  Each
# record that it confirmed must be in its store.  A record is confirmed when
# RecordStore.flush() gave True after it was added: the Recorder then says
# that it is on the disk.
#
# SIGKILL ends the process only, so the operating system still writes what it
# has.  chaos/recorder_power_removal.py uses the functions of this file, and
# removes the power of a host.
#
# Usage
# ~~~~~
# pytest [-s] src/aiko_services/tests/integration/test_recorder_abrupt_stop.py

from concurrent.futures import ThreadPoolExecutor
import json
import random
import subprocess
import time
import zlib

import pytest

from aiko_services.tests.integration.mqtt_server import (
    MqttServer, requires_mosquitto, wait_for
)

pytestmark = requires_mosquitto

SERVERS = 8                      # each one has a Recorder, at the same time
KILLS = 25                       # of each Recorder: 200 in all

# The command "aiko_recorder" with its usual store.  It appends the number and
# the text of each confirmed record to a file.  STORE CONFIRMED FILE_SIZE
RECORDER = """
import os, sys
from aiko_services.main import record_store, recorder_cli

store_url, confirmed, file_size = sys.argv[1:4]
output = os.open(confirmed, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
record_store.record_store_args.__defaults__ = (int(file_size), False)
Store = record_store.RecordStoreFileImpl
add, flush = Store.add, Store.flush
added = []

def test_add(self, kind, source, payload, key=None):
    number = add(self, kind, source, payload, key)
    if number is not None and "/load/" in source and payload is not None:
        added.append(f"{number} {payload}\\n")
    return number

def test_flush(self, kind=None):
    is_flushed = flush(self, kind)
    if is_flushed and added:
        os.write(output, "".join(added).encode())
        added.clear()
    return is_flushed

Store.add, Store.flush = test_add, test_flush
recorder_cli.main(["run", "--store", store_url, *sys.argv[4:]])
"""

# Sends log records until it is stopped: RATE.  Each text has its checksum
LOAD = """
import os, sys, time, zlib
import paho.mqtt.client as mqtt
from aiko_services.main.utilities import get_namespace

client = mqtt.Client()
client.connect(os.environ["AIKO_MQTT_HOST"], int(os.environ["AIKO_MQTT_PORT"]))
client.loop_start()
start, number, rate = time.monotonic(), 0, float(sys.argv[1])
name = f"{time.time_ns():x}"
while True:
    while number < (time.monotonic() - start) * rate:
        text = f"{name}-{number} " + "x" * (number * 37 % 150)
        client.publish(f"{get_namespace()}/load/{number % 8}/0/log",
            f"{zlib.crc32(text.encode()):08x} {text}")
        number += 1
    time.sleep(0.005)
"""

# Compares a store with the confirmed records on the standard input: STORE
CHECK = """
import collections, json, os, sys
from aiko_services.main import *
from aiko_services.main.record_store import (
    RecordStoreFileImpl, record_store_args)
from aiko_services.main.storage import StorageFileImpl
from aiko_services.tests.integration.test_recorder_abrupt_stop import (
    is_correct_text)

confirmed = {}
for line in sys.stdin:
    if line.endswith("\\n"):               # the last write can be a part
        number, _, text = line[:-1].partition(" ")
        confirmed[int(number)] = text
os.chdir(sys.argv[1])
storage = StorageFileImpl.create_storage("check", register_service=False)
store = compose_instance(
    RecordStoreFileImpl, record_store_args(storage, read_only=True))
report = store.check()["log"]
records = {record.number: record.payload for record in store.read("log")
           if record.flag is None and "/load/" in record.source}
texts = collections.Counter(records.values())
print(json.dumps({
    "confirmed": len(confirmed), "stored": len(records),
    "lost": sum(records.get(number) != text
                for number, text in confirmed.items()),
    "wrong": sum(not is_correct_text(text) for text in texts),
    "repeated": sum(count - 1 for count in texts.values()),
    "files": report["files"], "abrupt": len(report["abrupt"]),
    "damaged": report["damaged"], "absent": report["absent"],
    "clock": len(report["clock"]), "problems": report["problems"]}))
"""

def is_correct_text(text):
    checksum, _, text = text.partition(" ")
    return checksum == f"{zlib.crc32(text.encode()):08x}"

def start_recorder(server, store, file_size, *options):
    return server.start("-c", RECORDER, f"file:{store}",
        str(server.directory / "confirmed"), str(file_size), *options)

def check_store(server, store, confirmed):
    """The report of CHECK.  "confirmed" is the text of the file"""

    output = subprocess.run([*server.command("-c", CHECK, str(store))],
        input=confirmed, env=server.environment(), cwd=server.directory,
        capture_output=True, text=True, timeout=120)
    assert output.returncode == 0, output.stderr
    return json.loads(output.stdout.splitlines()[-1])

def kill_at_random_times(seed):
    """Half of the Recorders have small files, so that a kill often occurs
    while a file closes, and its index and the summary are written"""

    chance = random.Random(seed)
    file_size = 8 * 1024 * 1024 if seed % 2 else 32 * 1024
    with MqttServer() as server:
        store = server.directory / "store"
        confirmed = server.directory / "confirmed"
        confirmed.touch()
        load = server.start("-c", LOAD, "2000")
        writing = 0
        for _ in range(KILLS):
            size = confirmed.stat().st_size
            recorder = start_recorder(server, store, file_size,
                "--write_period", "0.1", "--storage_free", "0")
            if chance.random() < 0.9:            # the others: during a start
                wait_for(lambda: confirmed.stat().st_size > size, 15)
                time.sleep(chance.uniform(0.0, 0.4))
            else:
                time.sleep(chance.uniform(0.0, 0.5))
            assert recorder.poll() is None, server.output(recorder)
            server.kill(recorder)
            writing += confirmed.stat().st_size > size
        assert load.poll() is None, server.output(load)
        server.stop(load)
        report = check_store(server, store, confirmed.read_text())
        doctor = server.start("-c", "from aiko_services.main.recorder import "
            "main; main()", "doctor", "--store", f"file:{store}", "--json")
        doctor.wait(timeout=60)
        checks = json.loads(server.output(doctor).splitlines()[-1])["checks"]
    faults = [check for check in checks if check["result"] == "FAULT" and
              "limit is" not in check["text"]]       # the disk of this host
    return {**report, "writing": writing, "faults": faults, "seed": seed}

def test_sigkill_at_random_times():
    with ThreadPoolExecutor(SERVERS) as executor:
        reports = list(executor.map(kill_at_random_times, range(SERVERS)))
    for report in reports:
        print(report)

    for report in reports:
        assert (report["lost"], report["wrong"], report["repeated"]) ==  \
            (0, 0, 0), report
        assert report["damaged"] == report["absent"] == 0, report
        assert report["faults"] == [], report
    # A kill while a file is made can leave its number not used
        assert {text for _, text in report["problems"]} <=  \
            {"absent, or it was never made"}, report
    # The test did what its name says
        assert report["confirmed"] > 1000, report
        assert report["writing"] > KILLS / 2, report
        assert report["abrupt"] >= report["writing"] - 1, report
    assert min(report["files"] for report in reports[::2]) > KILLS

def test_the_check_finds_a_lost_record():
    """A check that finds nothing is not a proof"""

    with MqttServer() as server:
        store = server.directory / "store"
        confirmed = server.directory / "confirmed"
        server.start("-c", LOAD, "500")
        recorder = start_recorder(server, store, 8 * 1024 * 1024,
            "--write_period", "0.1", "--storage_free", "0")
        assert wait_for(lambda: confirmed.exists() and
            len(confirmed.read_text().splitlines()) > 200, 15),  \
            server.output(recorder)
        server.kill(recorder)
        lines = confirmed.read_text()
        assert check_store(server, store, lines)["lost"] == 0

        data = store / "log/0"
        content = data.read_bytes()
        data.write_bytes(content[:len(content) // 2])     # cut the file
        report = check_store(server, store, lines)
    assert report["lost"] > 10, report
    assert report["wrong"] == 0

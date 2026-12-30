#!/usr/bin/env python3
#
# Aiko Services tests: measure the Recorder and its store on this host
# ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
# The store has 128 active sources, and 20,000 old ones with one record each.
# One more source has one record in each file.  The result is a table in
# Markdown.  The MQTT server is a private one.
#
# Usage
# ~~~~~
# recorder_performance.py [--directory DIRECTORY] [--files 8] [--seconds 5]
#
#   DIRECTORY  is on the disk to measure.  A temporary directory is made in
#              it, and removed at the end

import argparse
import json
import os
from pathlib import Path
import platform
import statistics
import subprocess
import sys
import tempfile
import time

import paho.mqtt.client as mqtt
import psutil

from aiko_services.main.utilities import get_namespace
from aiko_services.tests.integration.mqtt_server import MqttServer, wait_for

ACTIVE = 128
OLD = 20_000
RATES = (100, 500, 1000, 2000, 5000, 10_000, 20_000)
TEXT = "2026-12-30T01:02:03.123456+00:00 INFO  [Test] a usual log message "

# Opens the store in a new process: STORE FUNCTION ARGUMENTS
STORE = """
import json, os, sys, time
import psutil
from aiko_services.main import recorder

rss = lambda: psutil.Process().memory_info().rss
before = rss()
start = time.perf_counter()
store = recorder.open_store("file:" + sys.argv[1])["record_store"]
result = {"open": time.perf_counter() - start, "memory": rss() - before}

def timed(function, *arguments):
    start = time.perf_counter()
    value = function(*arguments)
    return time.perf_counter() - start, value

def fill(files, active, old, text):
    number = 0
    start = time.perf_counter()
    file = -1
    while True:
        newest = store.check(quick=True)["log"]["files"]  \\
            if number % 1000 == 0 else file
        if newest > files:
            break
        if newest != file:                    # one record in each file
            file = newest
            store.add("log", "test/rare/1/0/log", f"{text}{number}")
        if number % 20 == 0 and number // 20 < old:
            store.add("log", f"test/old/{number // 20}/0/log", text)
        store.add("log", f"test/active/{number % active}/0/log",
                  f"{text}{number}")
        number += 1
        if number % 1000 == 0:
            assert store.flush()
    result["seconds"] = time.perf_counter() - start

def flush(text):
    for count, rounds in ((1, 100), (100, 50), (1000, 30)):
        times = []
        for _ in range(rounds):
            for number in range(count):
                store.add("log", "test/active/1/0/log", f"{text}{number}")
            seconds, is_flushed = timed(store.flush)
            assert is_flushed
            times.append(seconds)
        result[str(count)] = times

def read():
    result["restore"], _ = timed(store.newest, "log",
        lambda source: True, 128, 256, 8)
    result["restored"] = rss() - before
    result["rare"], records = timed(store.read, "log", ["test/rare/1/0/log"])
    result["rare_count"] = len([r for r in records if r.source != "*"])
    result["newest"], _ = timed(
        store.read, "log", ["test/active/1/0/log"], 256)
    result["list"], sources = timed(store.list, "log")
    result["sources"] = len(sources)

{"fill": fill, "flush": flush, "read": read}[sys.argv[2]](
    *json.loads(sys.argv[3]))
assert store.close()
print(json.dumps(result))
"""

# The command "aiko_recorder", which appends to a file the number of records
# and the seconds of each flush: STORE FLUSHES
RECORDER = """
import os, sys, time
from aiko_services.main import record_store, recorder_cli

output = os.open(sys.argv[2], os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
Store = record_store.RecordStoreFileImpl
flush = Store.flush

def test_flush(self, kind=None):
    count = self.waiting()
    start = time.perf_counter()
    is_flushed = flush(self, kind)
    if count and is_flushed:
        os.write(output,
            f"{count} {time.perf_counter() - start}\\n".encode())
    return is_flushed

Store.flush = test_flush
recorder_cli.main(["run", "--store", "file:" + sys.argv[1],
                   "--storage_free", "1"])
"""

def store_process(server, store, function, *arguments):
    process = subprocess.run(server.command(
        "-c", STORE, str(store), function, json.dumps(arguments)),
        env=server.environment(), cwd=server.directory, capture_output=True,
        text=True)
    if process.returncode != 0:
        sys.exit(process.stderr)
    return json.loads(process.stdout.splitlines()[-1])

def ms(seconds):
    return f"{1000 * seconds:,.1f} ms"

def mb(size):
    return f"{size / 1e6:,.1f} MB"

def spread(times):
    times = sorted(times)
    return (f"{ms(statistics.median(times))}, "
            f"{ms(times[int(0.95 * (len(times) - 1))])}, {ms(times[-1])}")

def flushes(path):
    if not path.exists():
        return []
    return [(int(count), float(seconds)) for count, seconds in
            (line.split() for line in path.read_text().splitlines())]

def send(client, rate, seconds):
    """The number of records sent, and the time it took"""

    number = 0
    start = time.perf_counter()
    while number < rate * seconds:
        due = min(rate * seconds, (time.perf_counter() - start) * rate)
        while number < due:
            client.publish(
                f"{get_namespace()}/active/{number % ACTIVE}/0/log",
                f"{TEXT}{number}")
            number += 1
        time.sleep(0.002)
    return number, time.perf_counter() - start

def measure_recorder(server, store, seconds, row):
    path = server.directory / "flushes"
    start = time.perf_counter()
    recorder = server.start("-c", RECORDER, str(store), str(path))
    client = mqtt.Client()
    client.max_queued_messages_set(0)
    client.connect(server.host, server.port)
    client.loop_start()

    def is_ready():
        client.publish(f"{get_namespace()}/active/0/0/log", "ready")
        time.sleep(0.05)
        return flushes(path)
    if not wait_for(is_ready, 60):
        sys.exit(server.output(recorder))
    row("Recorder start, to its first stored record (write period 1 s)",
        f"{time.perf_counter() - start:.1f} s")
    time.sleep(1.5)

    process = psutil.Process(recorder.pid)
    for rate in RATES:
        old = flushes(path)
        cpu = sum(process.cpu_times()[:2])
        number, elapsed = send(client, rate, seconds)
        def arrived():
            return sum(count for count, _ in flushes(path)[len(old):])
        last = -1
        while arrived() not in (number, last):
            last = arrived()
            time.sleep(3.0)
        cpu = sum(process.cpu_times()[:2]) - cpu
        new = flushes(path)[len(old):]
        row(f"{rate:,} records each second for {seconds} s",
            f"sent at {number / elapsed:,.0f}/s, "
            f"{100 * cpu / elapsed:.0f}% of one CPU, "
            f"{number - arrived():,} not stored, longest flush "
            f"{ms(max((time for _, time in new), default=0))}, memory "
            f"{mb(process.memory_info().rss)}")
        if arrived() < number or number / elapsed < 0.9 * rate:
            break
    client.disconnect()
    client.loop_stop()
    server.stop(recorder, 20)

def main():
    parser = argparse.ArgumentParser(
        description="Measure the Recorder and its store on this host")
    parser.add_argument("--directory", default=None,
        help="on the disk to measure.  Default: the temporary directory")
    parser.add_argument("--files", type=int, default=8,
        help="closed files of 8 MB in the store.  Default: 8")
    parser.add_argument("--seconds", type=int, default=5,
        help="for each rate.  Default: 5")
    arguments = parser.parse_args()

    print(f"Host: {platform.system()} {platform.machine()}, "
          f"Python {platform.python_version()}\n\n| Measurement | Result |\n"
          "|---|---|", flush=True)
    def row(name, value):
        print(f"| {name} | {value} |", flush=True)

    with MqttServer() as server, tempfile.TemporaryDirectory(
        prefix="recorder_performance_", dir=arguments.directory) as directory:
        store = Path(directory) / "store"
        fill = store_process(
            server, store, "fill", arguments.files, ACTIVE, OLD, TEXT)
        os.sync()
        files = [path for path in (store / "log").resolve().iterdir()
                 if path.is_file()]
        size = sum(path.stat().st_size for path in files
                   if path.name.isdigit())
        index = sum(path.stat().st_size for path in files
                    if path.name.endswith(".index"))
        lines = sum(path.read_bytes().count(b"\n") for path in files
                    if path.name.isdigit())
        row("Store", f"{lines:,} records, {arguments.files} closed files")
        row("Disk use", f"{size / lines:.0f} bytes for each record, "
            f"and {100 * index / size:.1f}% for the indexes")
        row("Write, with a flush for each 1,000 records",
            f"{lines / fill['seconds']:,.0f} records each second")
        row("Summary", mb((store / "log/summary").stat().st_size))

        flush = store_process(server, store, "flush", TEXT)
        for count in ("1", "100", "1000"):
            row(f"Flush of {int(count):,} (median, 95%, longest)",
                spread(flush[count]))
        read = store_process(server, store, "read")
        row("Open the store, in a new process",
            f"{ms(read['open'])}, {mb(read['memory'])} of memory")
        row("Restore 128 ring buffers of 256 records",
            f"{ms(read['restore'])}, {mb(read['restored'])} with the store")
        row(f"Read a source with {read['rare_count']} records, one in each "
            "file", ms(read["rare"]))
        row("Read the newest 256 records of an active source",
            ms(read["newest"]))
        row(f"List {read['sources']:,} sources", ms(read["list"]))
        measure_recorder(server, store, arguments.seconds, row)
    return 0

if __name__ == "__main__":
    sys.exit(main())

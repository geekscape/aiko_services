#!/usr/bin/env python3
#
# StoreForward HTTP gate: an edge and a server SegmentStoreForward Actor,
# "store_state: both", with large files and faults (MVP plan Y3.7)
# ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
# Runs the two Actors of one Aiko Services source tree ("--src"), so that
# the same run compares two versions.  The edge sends its outbox to the
# server through network_chaos_monkey.py.  A consumer moves each file
# that arrives in the server inbox to "consumed/", as a reader does.
#
# Phases ...
#   rate:  "--burst" files written at once, link up, no fault: the time
#          until the last one is consumed gives the transfer rate
#   soak:  one file each "--period" seconds for "--duration" seconds.  Each
#          "--fault_period" seconds the next fault of the cycle ...
#            link_hardfail   the proxy stops for 30 s
#            link_drop       the proxy kills connections mid-flow for 60 s
#            server_kill     SIGKILL of the server Actor, restart after 5 s
#            edge_kill       SIGKILL of the edge Actor, restart after 5 s
#   drain: no new files, no faults, until each file is consumed
#
# Checks: each file is consumed exactly once, with the same SHA-256; no
# file stays in the edge outbox.  Reports the order inversions (a file
# consumed before an earlier name) and the transfer rate.
#
# Usage
# ~~~~~
# ./store_forward_http_gate.py --src SRC --root DIRECTORY  \
#     [--size 20000000] [--burst 10] [--duration 600] [--period 10]  \
#     [--fault_period 120] [--faults link_hardfail,link_drop,...]
#
# SRC is the "src" directory of an Aiko Services tree.  DIRECTORY is
# deleted and created again; each process writes a log file there.  The
# process MQTT connection points at a closed port (no MQTT server).
# Exit status 0 when each check passes
#
# To Do
# ~~~~~
# - The MQTT transport, once the receiving end (MVP plan Y4) exists

import argparse
import hashlib
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

FAULTS = ["link_hardfail", "link_drop", "server_kill", "edge_kill"]
_CHAOS_MONKEY = Path(__file__).resolve().parent / "network_chaos_monkey.py"

def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]

def wait_listening(port, timeout=20.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), 0.5):
                return True
        except OSError:
            time.sleep(0.1)
    return False

class Gate:
    def __init__(self, arguments):
        self.arguments = arguments
        self.root = Path(arguments.root).resolve()
        shutil.rmtree(self.root, ignore_errors=True)
        for path in ("edge/in", "edge/out", "edge/partial", "edge/staging",
                     "server/in", "server/out", "server/partial",
                     "consumed", "logs"):
            (self.root / path).mkdir(parents=True)
        self.server_port, self.proxy_port = free_port(), free_port()
        self.env = dict(os.environ, PYTHONPATH=str(Path(arguments.src)),
            AIKO_NAMESPACE="aikotest", AIKO_MQTT_HOST="127.0.0.1",
            AIKO_MQTT_PORT=str(free_port()), AIKO_LOG_MQTT="false",
            AIKO_LOG_LEVEL="INFO", PYTHONUNBUFFERED="1")
        self.processes = {}
        self.written = {}         # name -> (sha256, time written)
        self.consumed = {}        # name -> [time consumed, ...]
        self.consumed_order = []
        self.bad_sha256 = []
        self.events = []          # (time, text)
        self._sequence = 0
        self._stop = threading.Event()

    def log(self, text):
        line = f"{time.strftime('%H:%M:%S')} gate {text}"
        self.events.append(line)
        print(line, flush=True)

    # Processes ------------------------------------------------------------ #

    def _start(self, name, command):
        log = open(self.root / "logs" / f"{name}.log", "a")
        log.write(f"\n===== start {time.strftime('%Y-%m-%d %H:%M:%S')}\n")
        log.flush()
        self.processes[name] = subprocess.Popen(command, env=self.env,
            stdout=log, stderr=subprocess.STDOUT, start_new_session=True,
            cwd=self.root)
        log.close()

    def _kill(self, name, sig=signal.SIGKILL):
        process = self.processes.get(name)
        if process and process.poll() is None:
            os.killpg(process.pid, sig)
            process.wait()

    def start_server(self):
        self._start("server", [sys.executable, "-c",
            "from aiko_services.main.store_forward.store_forward import main;"
            " main()", "server", "--name", "gate_server",
            "--inbox", str(self.root / "server/in"),
            "--outbox", str(self.root / "server/out"),
            "--partial_directory", str(self.root / "server/partial"),
            "--http_port_range", str(self.server_port),
            "--bind", "127.0.0.1", "--powered_up_seconds", "0"])
        wait_listening(self.server_port)

    def start_edge(self):
        self._start("edge", [sys.executable, "-c",
            "from aiko_services.main.store_forward.store_forward import main;"
            " main()", "edge", "--name", "gate_edge",
            "--inbox", str(self.root / "edge/in"),
            "--outbox", str(self.root / "edge/out"),
            "--partial_directory", str(self.root / "edge/partial"),
            "--server_url", f"http://127.0.0.1:{self.proxy_port}",
            "--powered_up_seconds", "0"])

    def start_proxy(self, behavior="proxy"):
        command = [sys.executable, str(_CHAOS_MONKEY), "serve",
            "--behavior", behavior, "--host", "127.0.0.1",
            "--frontend_port", str(self.proxy_port),
            "--backend_host", "127.0.0.1",
            "--backend_port", str(self.server_port)]
        if behavior == "drop_midstream":
            command += ["--drop_chance", "0.5", "--drop_min_delay", "1",
                        "--drop_max_delay", "5"]
        self._start("proxy", command)
        wait_listening(self.proxy_port)

    def stop_all(self):
        self._stop.set()
        for name in list(self.processes):
            self._kill(name, signal.SIGTERM)

    # Files ----------------------------------------------------------------- #

    def write_file(self):
        self._sequence += 1
        name = f"{time.strftime('%Y-%m-%d_%H-%M-%S')}_{self._sequence:06d}.mp4"
        data = os.urandom(self.arguments.size)
        staging = self.root / "edge/staging" / name
        staging.write_bytes(data)
        os.replace(staging, self.root / "edge/out" / name)  # atomic
        self.written[name] = (hashlib.sha256(data).hexdigest(),
                              time.monotonic())
        return name

    def consumer(self):
        inbox, consumed = self.root / "server/in", self.root / "consumed"
        while not self._stop.is_set():
            for entry in sorted(os.scandir(inbox), key=lambda e: e.name):
                if entry.name.startswith(".") or not entry.is_file():
                    continue
                now = time.monotonic()
                target = consumed / f"{entry.name}.{now:.3f}"
                os.replace(entry.path, target)
                sha256 = hashlib.sha256(target.read_bytes()).hexdigest()
                target.unlink()
                self.consumed.setdefault(entry.name, []).append(now)
                self.consumed_order.append(entry.name)
                expected = self.written.get(entry.name, (None,))[0]
                if sha256 != expected:
                    self.bad_sha256.append(entry.name)
            time.sleep(0.2)

    def all_consumed(self):
        return all(name in self.consumed for name in self.written)

    def wait_consumed(self, timeout):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline and not self.all_consumed():
            time.sleep(0.5)
        return self.all_consumed()

    # Faults ---------------------------------------------------------------- #

    def fault(self, name):
        self.log(f"fault {name}")
        if name == "link_hardfail":
            self._kill("proxy", signal.SIGTERM)
            self._sleep(30)
            self.start_proxy()
        elif name == "link_drop":
            self._kill("proxy", signal.SIGTERM)
            self.start_proxy("drop_midstream")
            self._sleep(60)
            self._kill("proxy", signal.SIGTERM)
            self.start_proxy()
        elif name == "server_kill":
            self._kill("server")
            self._sleep(5)
            self.start_server()
        elif name == "edge_kill":
            self._kill("edge")
            self._sleep(5)
            self.start_edge()
        self.log(f"fault {name} ended")

    def _sleep(self, seconds):
        self._stop.wait(seconds)

    # Run ------------------------------------------------------------------- #

    def run(self):
        arguments = self.arguments
        self.start_server()
        self.start_proxy()
        self.start_edge()
        threading.Thread(target=self.consumer, daemon=True).start()
        time.sleep(3)

        self.log(f"rate: {arguments.burst} files of {arguments.size} B")
        rate_start = time.monotonic()
        burst = [self.write_file() for _ in range(arguments.burst)]
        rate_ok = self.wait_consumed(arguments.rate_timeout)
        rate_time = max(max(self.consumed.get(name, [time.monotonic()])[0]
                            for name in burst) - rate_start, 0.001)
        rate = arguments.burst * arguments.size / rate_time / 1e6
        self.log(f"rate: {rate:.1f} MB/s ({rate_time:.1f} s), all consumed "
                 f"{rate_ok}")

        faults = [f for f in arguments.faults.split(",") if f]
        self.log(f"soak: {arguments.duration} s, a file each "
                 f"{arguments.period} s, faults {faults}")
        soak_end = time.monotonic() + arguments.duration
        next_fault = time.monotonic() + arguments.fault_period / 2
        fault_index = 0
        fault_thread = None
        while time.monotonic() < soak_end:
            self.write_file()
            if faults and time.monotonic() >= next_fault  \
                    and not (fault_thread and fault_thread.is_alive()):
                fault_thread = threading.Thread(target=self.fault,
                    args=(faults[fault_index % len(faults)],), daemon=True)
                fault_thread.start()
                fault_index += 1
                next_fault = time.monotonic() + arguments.fault_period
            time.sleep(arguments.period)
        if fault_thread:
            fault_thread.join()

        self.log("drain")
        drained = self.wait_consumed(arguments.drain_timeout)
        time.sleep(5)                  # a late duplicate
        self.stop_all()
        return self.report(rate, rate_time, drained, fault_index)

    def report(self, rate, rate_time, drained, fault_count):
        outbox = [n for n in os.listdir(self.root / "edge/out")
                  if not n.startswith(".")]
        missing = sorted(set(self.written) - set(self.consumed))
        duplicates = {n: len(t) for n, t in self.consumed.items() if len(t) > 1}
        extra = sorted(set(self.consumed) - set(self.written))
        inversions = sum(1 for i, name in enumerate(self.consumed_order)
            if any(other > name for other in self.consumed_order[:i]))
        checks = {
            "each file consumed": not missing and drained,
            "no file consumed twice": not duplicates,
            "no file that was not written": not extra,
            "same SHA-256": not self.bad_sha256,
            "edge outbox empty": not outbox,
        }
        result = {"src": self.arguments.src, "files": len(self.written),
            "bytes_each": self.arguments.size, "rate_MB_s": round(rate, 2),
            "rate_seconds": round(rate_time, 1), "faults": fault_count,
            "order_inversions": inversions, "missing": missing[:10],
            "duplicates": duplicates, "extra": extra[:10],
            "bad_sha256": self.bad_sha256[:10], "outbox_left": outbox[:10],
            "checks": checks}
        (self.root / "result.json").write_text(json.dumps(result, indent=2))
        for name, ok in checks.items():
            print(f"{'PASS' if ok else 'FAIL'}  {name}")
        print(json.dumps({k: v for k, v in result.items() if k != "checks"}))
        return all(checks.values())

def main():
    parser = argparse.ArgumentParser(description=
        "StoreForward HTTP gate: two Actors, large files and faults")
    parser.add_argument("--src", required=True,
        help="Aiko Services 'src' directory to run")
    parser.add_argument("--root", required=True,
        help="Test directory, deleted and created again")
    parser.add_argument("--size", type=int, default=20_000_000,
        help="Bytes for each file")
    parser.add_argument("--burst", type=int, default=10,
        help="Files written at once for the transfer rate")
    parser.add_argument("--duration", type=float, default=600.0,
        help="Seconds of the soak phase")
    parser.add_argument("--period", type=float, default=10.0,
        help="Seconds between files in the soak phase")
    parser.add_argument("--fault_period", type=float, default=120.0,
        help="Seconds between faults")
    parser.add_argument("--faults", default=",".join(FAULTS),
        help=f"Comma separated, from {FAULTS}, empty for none")
    parser.add_argument("--rate_timeout", type=float, default=600.0)
    parser.add_argument("--drain_timeout", type=float, default=900.0)
    arguments = parser.parse_args()
    gate = Gate(arguments)
    try:
        passed = gate.run()
    finally:
        gate.stop_all()
    sys.exit(0 if passed else 1)

if __name__ == "__main__":
    main()

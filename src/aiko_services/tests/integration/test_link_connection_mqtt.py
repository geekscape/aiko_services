# Usage
# ~~~~~
# pytest [-s] integration/test_link_connection_mqtt.py
#
# Integration tests for the StoreForward link connection
# (main/store_forward/link_connection_mqtt.py), with a real "mosquitto" MQTT
# server on a free local port.  The link connects through the Aiko Services
# network chaos monkey (tests/chaos/network_chaos_monkey.py, "serve" mode),
# which injects each network fault.  Skipped when "mosquitto" isn't
# installed.  Each fault of the MVP plan Y2.3 has a test ...
#
# - Server down at the start, then up (chaos monkey "hardfail")
# - Server unreachable at the start (chaos monkey "blackhole")
# - Server unreachable while connected (chaos monkey process stopped)
# - Connection dropped during publishes (chaos monkey "drop_midstream")
# - Server restart: the subscriptions are made again
# - Password refused, then accepted
# - Publish while disconnected, and a full queue
# - Host name not resolved, and a start after a stop
#
# To Do
# ~~~~~
# - None, yet !

import os
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time

import pytest

pytest.importorskip("paho.mqtt.client")

from aiko_services.main.connection import ConnectionState
from aiko_services.main.store_forward.link_connection_mqtt import (
    LinkConnectionMQTT)

_MOSQUITTO_PATHS = ["/opt/homebrew/sbin", "/usr/local/sbin", "/usr/sbin"]
_MOSQUITTO_PASSWD_PATHS = ["/opt/homebrew/bin", "/usr/local/bin", "/usr/bin"]
_TIMEOUT = 20.0  # seconds
_CHAOS_MONKEY = os.path.join(os.path.dirname(__file__),
    "..", "chaos", "network_chaos_monkey.py")
_TOPIC = "test/link/answer"

def _find(name, directories):
    path = shutil.which(name)
    if not path:
        for directory in directories:
            candidate = os.path.join(directory, name)
            if os.access(candidate, os.X_OK):
                return candidate
    return path

MOSQUITTO = _find("mosquitto", _MOSQUITTO_PATHS)
MOSQUITTO_PASSWD = _find("mosquitto_passwd", _MOSQUITTO_PASSWD_PATHS)
pytestmark = pytest.mark.skipif(not MOSQUITTO, reason="mosquitto not installed")

def _free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]

def _wait_listening(port, process):
    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                return process
        except OSError:
            time.sleep(0.05)
    process.kill()
    raise RuntimeError(f"nothing listening on port {port}")

def _start_mosquitto(tmp_path, port, password_file=None, extra=""):
    configuration = tmp_path / "mosquitto.conf"
    text = f"listener {port} 127.0.0.1\n{extra}"
    if password_file:
        text += f"allow_anonymous false\npassword_file {password_file}\n"
    else:
        text += "allow_anonymous true\n"
    configuration.write_text(text)
    process = subprocess.Popen([MOSQUITTO, "-c", str(configuration)],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return _wait_listening(port, process)

def _start_chaos_monkey(behavior, frontend_port, backend_port, **drop):
    command = [sys.executable, _CHAOS_MONKEY, "serve",
        "--behavior", behavior, "--host", "127.0.0.1",
        "--frontend_port", str(frontend_port),
        "--backend_host", "127.0.0.1", "--backend_port", str(backend_port)]
    for name, value in drop.items():
        command += [f"--{name}", str(value)]
    process = subprocess.Popen(command,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return _wait_listening(frontend_port, process)

def _stop(process):
    if process and process.poll() is None:
        process.send_signal(signal.SIGCONT)  # in case it was stopped
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()

def _wait_for(condition, timeout=_TIMEOUT):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.02)
    return False

class _Recorder:
    def __init__(self):
        self.lock = threading.Lock()
        self.messages = []
        self.published = []   # (token, published)
        self.states = []

    def on_message(self, topic, payload):
        with self.lock:
            self.messages.append((topic, payload))

    def on_published(self, token, published):
        with self.lock:
            self.published.append((token, published))

    def on_state(self, connection, state):
        with self.lock:
            self.states.append(state)

def _link(port, recorder, query="keepalive=5&connect_timeout=2",
          user=None, **kwargs):
    authority = f"{user}@127.0.0.1:{port}" if user else f"127.0.0.1:{port}"
    link = LinkConnectionMQTT(f"mqtt://{authority}/?{query}", "test",
        topics=[_TOPIC], on_message=recorder.on_message,
        on_published=recorder.on_published,
        backoff_minimum=0.1, backoff_maximum=0.5, **kwargs)
    link.connection.add_handler(recorder.on_state)
    return link

@pytest.fixture
def servers(tmp_path):
    processes = {}
    yield processes
    for process in processes.values():
        _stop(process)

# --------------------------------------------------------------------------- #

def test_publish_and_receive(tmp_path, servers):
    port = _free_port()
    servers["mosquitto"] = _start_mosquitto(tmp_path, port)
    recorder = _Recorder()
    link = _link(port, recorder)
    try:
        link.start()
        assert _wait_for(link.is_connected)
        assert link.connection.get_state() == ConnectionState.TRANSPORT
        assert link.status()["reason"] is None
        assert link.publish(_TOPIC, b"(okay 1)", token=1)
        assert _wait_for(lambda: recorder.published == [(1, True)])
        assert _wait_for(lambda: recorder.messages == [(_TOPIC, b"(okay 1)")])
    finally:
        link.stop()
    assert link.connection.get_state() == ConnectionState.NONE
    assert link.status()["reason"] == "stopped"
    assert recorder.states == [ConnectionState.NONE,
        ConnectionState.TRANSPORT, ConnectionState.NONE]

def test_server_down_at_start_hardfail(tmp_path, servers):
    port = _free_port()
    proxy_port = _free_port()
    servers["mosquitto"] = _start_mosquitto(tmp_path, port)
    recorder = _Recorder()
    link = _link(proxy_port, recorder)  # nothing listens: refused
    try:
        link.start()
        assert _wait_for(lambda: link.metrics["connects"] == 0
                         and link.status()["reason"] == "tcp")
        assert not link.publish(_TOPIC, b"(okay 1)")
        servers["proxy"] = _start_chaos_monkey("proxy", proxy_port, port)
        assert _wait_for(link.is_connected)
    finally:
        link.stop()

def test_server_unreachable_at_start_blackhole(tmp_path, servers):
    port = _free_port()
    proxy_port = _free_port()
    servers["mosquitto"] = _start_mosquitto(tmp_path, port)
    servers["proxy"] = _start_chaos_monkey("sink", proxy_port, port)
    recorder = _Recorder()
    link = _link(proxy_port, recorder, query="keepalive=5&connect_timeout=1")
    try:
        link.start()
        assert _wait_for(lambda: link.status()["reason"] == "timeout")
        assert not link.is_connected()
        _stop(servers.pop("proxy"))
        servers["proxy"] = _start_chaos_monkey("proxy", proxy_port, port)
        assert _wait_for(link.is_connected)
    finally:
        link.stop()

def test_server_unreachable_while_connected(tmp_path, servers):
    port = _free_port()
    proxy_port = _free_port()
    servers["mosquitto"] = _start_mosquitto(tmp_path, port)
    servers["proxy"] = _start_chaos_monkey("proxy", proxy_port, port)
    recorder = _Recorder()
    link = _link(proxy_port, recorder, query="keepalive=1&connect_timeout=1")
    try:
        link.start()
        assert _wait_for(link.is_connected)
        servers["proxy"].send_signal(signal.SIGSTOP)  # no packet moves
        assert link.publish(_TOPIC, b"(okay 1)", token=1)
        assert _wait_for(lambda: not link.is_connected(), timeout=10)
        assert link.status()["reason"] in ("disconnected", "timeout")
        assert recorder.published == [(1, False)]  # no PUBACK: not confirmed
        servers["proxy"].send_signal(signal.SIGCONT)
        assert _wait_for(link.is_connected)
    finally:
        link.stop()

def test_connection_dropped_during_publish(tmp_path, servers):
    port = _free_port()
    proxy_port = _free_port()
    servers["mosquitto"] = _start_mosquitto(tmp_path, port)
    servers["proxy"] = _start_chaos_monkey("drop_midstream", proxy_port, port,
        drop_chance=1.0, drop_min_delay=0.3, drop_max_delay=0.6)
    recorder = _Recorder()
    link = _link(proxy_port, recorder)
    accepted = 0
    try:
        link.start()
        deadline = time.monotonic() + 6.0
        while time.monotonic() < deadline:
            if link.publish(_TOPIC, b"x" * 10000, token=accepted):
                accepted += 1
            time.sleep(0.01)
        assert link.metrics["disconnects"] >= 2
        assert _wait_for(lambda: len(recorder.published) == accepted)
    finally:
        link.stop()
    tokens = [token for token, _ in recorder.published]
    assert sorted(tokens) == list(range(accepted))  # each one exactly once
    assert any(published for _, published in recorder.published)

def test_server_restart_subscribes_again(tmp_path, servers):
    port = _free_port()
    servers["mosquitto"] = _start_mosquitto(tmp_path, port)
    recorder = _Recorder()
    link = _link(port, recorder)
    try:
        link.start()
        assert _wait_for(link.is_connected)
        _stop(servers.pop("mosquitto"))
        assert _wait_for(lambda: not link.is_connected())
        assert link.status()["reason"] == "disconnected"
        servers["mosquitto"] = _start_mosquitto(tmp_path, port)
        assert _wait_for(link.is_connected)
        assert link.publish(_TOPIC, b"(okay 2)", token=2)
        assert _wait_for(lambda: (_TOPIC, b"(okay 2)") in recorder.messages)
        assert link.metrics["connects"] == 2
    finally:
        link.stop()

@pytest.mark.skipif(not MOSQUITTO_PASSWD, reason="mosquitto_passwd missing")
def test_password_refused_then_accepted(tmp_path, servers):
    port = _free_port()
    password_file = tmp_path / "mosquitto.passwd"
    subprocess.run([MOSQUITTO_PASSWD, "-b", "-c", str(password_file),
        "edge", "right"], check=True, capture_output=True)
    os.chmod(password_file, 0o600)
    servers["mosquitto"] = _start_mosquitto(tmp_path, port, password_file)
    secret = tmp_path / "secret"
    secret.write_text("wrong\n")
    recorder = _Recorder()
    link = _link(port, recorder, user="edge",
        query=f"password_file={secret}&connect_timeout=2")
    try:
        link.start()
        assert _wait_for(lambda: link.metrics["refusals"] >= 1)
        assert link.status()["reason"].startswith("refused_")
        assert not link.is_connected()
    finally:
        link.stop()
    secret.write_text("right\n")
    link = _link(port, recorder, user="edge",
        query=f"password_file={secret}&connect_timeout=2")
    try:
        link.start()
        assert _wait_for(link.is_connected)
    finally:
        link.stop()

def test_publish_refused_while_disconnected_and_when_queue_full(
        tmp_path, servers):
    port = _free_port()
    proxy_port = _free_port()
    servers["mosquitto"] = _start_mosquitto(tmp_path, port)
    servers["proxy"] = _start_chaos_monkey("proxy", proxy_port, port)
    recorder = _Recorder()
    link = _link(proxy_port, recorder, queue_size=2,
        query="keepalive=5&connect_timeout=1")
    assert not link.publish(_TOPIC, b"(okay 0)")  # not started
    try:
        link.start()
        assert _wait_for(link.is_connected)
        servers["proxy"].send_signal(signal.SIGSTOP)  # no PUBACK arrives
        assert link.publish(_TOPIC, b"(okay 1)", token=1)
        assert link.publish(_TOPIC, b"(okay 2)", token=2)
        assert not link.publish(_TOPIC, b"(okay 3)", token=3)  # queue full
        assert link.metrics["refused"] == 2
    finally:
        link.stop()
    assert sorted(recorder.published) == [(1, False), (2, False)]

def test_host_not_resolved(servers):
    recorder = _Recorder()
    link = LinkConnectionMQTT("mqtt://host.invalid", "test",
        backoff_minimum=0.1, backoff_maximum=0.5)
    try:
        link.start()
        assert _wait_for(lambda: link.status()["reason"] == "resolve")
    finally:
        link.stop()

def test_start_after_stop(tmp_path, servers):
    port = _free_port()
    servers["mosquitto"] = _start_mosquitto(tmp_path, port)
    recorder = _Recorder()
    link = _link(port, recorder)
    try:
        link.start()
        assert _wait_for(link.is_connected)
        link.stop()
        assert not link.is_connected()
        link.start()
        assert _wait_for(link.is_connected)
        assert link.metrics["connects"] == 2
    finally:
        link.stop()

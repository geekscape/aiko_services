# Usage
# ~~~~~
# pytest [-s] integration/test_mqtt_fault_hypotheses.py
#
# Tests of the fault hypotheses C1, C2, C5, C6 and C9 of the process MQTT
# connection (main/message/mqtt.py), with a real "mosquitto" MQTT server.
# Source: the StoreForward transports design, section 9.1.  The results are
# in documentation/design/store_forward/mqtt_connection_fault_check.md
#
# Each test states the correct behavior.  A test for a fault that is real
# is marked "xfail(strict=True)": when the fault is fixed, the test passes,
# pytest reports XPASS as a failure, and the mark must then be removed.
# C14 is checked by a read of the code (main/event.py), not here
#
# To Do
# ~~~~~
# - Remove each xfail mark when Phase X6 fixes the fault

import logging
import os
import shutil
import signal
import socket
import subprocess
import threading
import time

import pytest

paho_client = pytest.importorskip("paho.mqtt.client")

from aiko_services.main.message import MessageState
from aiko_services.main.message.mqtt import MQTT

_MOSQUITTO_PATHS = ["/opt/homebrew/sbin", "/usr/local/sbin", "/usr/sbin"]
_MOSQUITTO_PASSWD_PATHS = ["/opt/homebrew/bin", "/usr/local/bin", "/usr/bin"]
_TIMEOUT = 10.0  # seconds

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

def _start_mosquitto(tmp_path, port, extra=""):
    configuration = tmp_path / "mosquitto.conf"
    configuration.write_text(f"listener {port} 127.0.0.1\n{extra}")
    process = subprocess.Popen([MOSQUITTO, "-c", str(configuration)],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                return process
        except OSError:
            time.sleep(0.05)
    process.kill()
    raise RuntimeError("mosquitto didn't start")

def _stop(process):
    if process and process.poll() is None:
        process.send_signal(signal.SIGCONT)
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

class _Observer:
    """A paho client that records each message with its QoS"""
    def __init__(self, port, topic):
        self.messages = []
        self.subscribed = threading.Event()
        self.client = paho_client.Client()
        self.client.on_message = lambda c, u, message:  \
            self.messages.append((message.payload, message.qos))
        self.client.on_subscribe = lambda c, u, m, q: self.subscribed.set()
        self.client.connect("127.0.0.1", port)
        self.client.subscribe(topic, qos=1)
        self.client.loop_start()
        assert self.subscribed.wait(_TIMEOUT)

    def publish(self, topic, payload):
        self.client.publish(topic, payload, qos=1).wait_for_publish(_TIMEOUT)

    def stop(self):
        self.client.loop_stop()
        self.client.disconnect()

@pytest.fixture
def mosquitto(tmp_path, monkeypatch):
    port = _free_port()
    monkeypatch.setenv("AIKO_MQTT_HOST", "127.0.0.1")
    monkeypatch.setenv("AIKO_MQTT_PORT", str(port))
    monkeypatch.delenv("AIKO_USERNAME", raising=False)
    monkeypatch.delenv("AIKO_PASSWORD", raising=False)
    monkeypatch.setenv("AIKO_MQTT_TLS", "false")
    state = {"port": port, "tmp_path": tmp_path, "process": None}
    yield state
    _stop(state["process"])

def _mqtt(**kwargs):
    mqtt = MQTT(**kwargs)
    assert _wait_for(lambda: mqtt.connected == MessageState.CONNECTED)
    return mqtt

# --------------------------------------------------------------------------- #

@pytest.mark.xfail(strict=True, reason="C1 is real: publish uses QoS 0")
def test_c1_publish_qos_1(mosquitto):
    mosquitto["process"] = _start_mosquitto(
        mosquitto["tmp_path"], mosquitto["port"], "allow_anonymous true\n")
    observer = _Observer(mosquitto["port"], "test/c1")
    mqtt = _mqtt()
    try:
        mqtt.publish("test/c1", "(c1)")
        assert _wait_for(lambda: observer.messages)
        assert observer.messages[0][1] == 1  # QoS of the publish
    finally:
        mqtt._disconnect()
        observer.stop()

@pytest.mark.xfail(strict=True, reason="C1 is real: subscribe uses QoS 0")
def test_c1_subscribe_qos_1(mosquitto):
    mosquitto["process"] = _start_mosquitto(
        mosquitto["tmp_path"], mosquitto["port"], "allow_anonymous true\n")
    received = []
    mqtt = _mqtt(message_handler=lambda c, u, message:
        received.append(message.qos), topics_subscribe=["test/c1"])
    observer = _Observer(mosquitto["port"], "test/unused")
    try:
        time.sleep(0.5)  # the subscription has no confirmation (C9)
        observer.publish("test/c1", "(c1)")
        assert _wait_for(lambda: received)
        assert received[0] == 1  # QoS granted to the subscription
    finally:
        mqtt._disconnect()
        observer.stop()

@pytest.mark.xfail(strict=True,
    reason="C2 is real: a publish while disconnected is lost in silence")
def test_c2_publish_while_disconnected_is_reported(mosquitto, caplog):
    mosquitto["process"] = _start_mosquitto(
        mosquitto["tmp_path"], mosquitto["port"], "allow_anonymous true\n")
    mqtt = _mqtt()
    try:
        _stop(mosquitto["process"])
        assert _wait_for(lambda: mqtt.connected != MessageState.CONNECTED)
        with caplog.at_level(logging.INFO):
            result = mqtt.publish("test/c2", "(lost)")
        reported = result is False or any(
            record.levelno >= logging.INFO and "test/c2" in record.getMessage()
            for record in caplog.records)
        assert reported, "the caller and the log have no sign of the loss"
    finally:
        mqtt._disconnect()

@pytest.mark.xfail(strict=True,
    reason="C5 is real: publish(wait=True) blocks the caller up to 2 s")
def test_c5_publish_wait_does_not_block(mosquitto):
    """A QoS 0 publish is "published" when paho writes it to the socket.
    So the wait blocks only when the socket buffer is full: here a large
    payload to a server that does not read"""

    mosquitto["process"] = _start_mosquitto(
        mosquitto["tmp_path"], mosquitto["port"], "allow_anonymous true\n")
    mqtt = _mqtt()
    try:
        mosquitto["process"].send_signal(signal.SIGSTOP)  # the server reads nothing
        start = time.monotonic()
        mqtt.publish("test/c5", b"x" * 16 * 1024 * 1024, wait=True)
        elapsed = time.monotonic() - start
        assert elapsed < 0.5, f"the caller waited {elapsed:.1f} s"
    finally:
        mosquitto["process"].send_signal(signal.SIGCONT)
        mqtt._disconnect()

def test_c5_last_will_change_off_the_mqtt_thread(mosquitto):
    """The deadlock path of the header BUG needs a call on the MQTT thread.
    process.py now queues each message for the event loop, so the
    Registrar calls set_last_will_and_testament() on the event loop.  The
    change completes, and its wait is short when the server answers"""

    mosquitto["process"] = _start_mosquitto(
        mosquitto["tmp_path"], mosquitto["port"], "allow_anonymous true\n")
    mqtt = _mqtt()
    try:
        start = time.monotonic()
        mqtt.set_last_will_and_testament("test/c5/lwt", "(absent)", False)
        assert _wait_for(lambda: mqtt.connected == MessageState.CONNECTED)
        assert time.monotonic() - start < 2.0
    finally:
        mqtt._disconnect()

@pytest.mark.skipif(not MOSQUITTO_PASSWD, reason="mosquitto_passwd missing")
@pytest.mark.xfail(strict=True,
    reason="C6 is real: a refused connection is not a visible state")
def test_c6_refused_connection_is_a_state(mosquitto, monkeypatch):
    password_file = mosquitto["tmp_path"] / "mosquitto.passwd"
    subprocess.run([MOSQUITTO_PASSWD, "-b", "-c", str(password_file),
        "edge", "right"], check=True, capture_output=True)
    os.chmod(password_file, 0o600)
    mosquitto["process"] = _start_mosquitto(
        mosquitto["tmp_path"], mosquitto["port"],
        f"allow_anonymous false\npassword_file {password_file}\n")
    monkeypatch.setenv("AIKO_USERNAME", "edge")
    monkeypatch.setenv("AIKO_PASSWORD", "wrong")
    states = []
    mqtt = MQTT(mqtt_state_handler=states.append, connection_required=False)
    try:
        time.sleep(3.0)
        assert mqtt.connected != MessageState.CONNECTED
        assert len(states) > 1, f"state handler saw only {states}"
    finally:
        mqtt._disconnect()

@pytest.mark.xfail(strict=True,
    reason="C9 is real: the SUBACK result is not checked")
def test_c9_subscription_result_is_checked(mosquitto):
    """mosquitto 2 with MQTT 3.1.1 grants a subscription that its ACL
    denies, then delivers nothing: a refusal (SUBACK 0x80) cannot be
    produced with it.  So this test checks that mqtt.py reads the SUBACK"""

    mosquitto["process"] = _start_mosquitto(
        mosquitto["tmp_path"], mosquitto["port"], "allow_anonymous true\n")
    mqtt = _mqtt(topics_subscribe=["test/c9"])
    try:
        assert mqtt.mqtt_client.on_subscribe is not None
    finally:
        mqtt._disconnect()

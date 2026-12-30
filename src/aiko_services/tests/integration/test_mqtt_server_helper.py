# Usage
# ~~~~~
# pytest [-s] integration/test_mqtt_server_helper.py
#
# Tests of the private MQTT server helper, "mqtt_server.py".
# Skipped when the "mosquitto" executable isn't installed.
#
# To Do
# ~~~~~
# - None, yet !

import os
import signal
import socket
import subprocess
import sys

import pytest

from aiko_services.tests.integration import mqtt_server
from aiko_services.tests.integration.mqtt_server import (
    MqttServer, REGISTRAR, requires_mosquitto, wait_for)

pytestmark = requires_mosquitto

_SLEEP = ("-c", "import time; print('ready'); time.sleep(60)")
_IGNORE_SIGTERM = ("-c",
    "import signal, time\n"
    "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
    "print('ready'); time.sleep(60)")

def _exists(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True

def _ready(server, process):
    return wait_for(lambda: "ready" in server.output(process))

def test_a_private_server():
    with MqttServer() as server:
        assert server.port != 1883
        assert server.host == "127.0.0.1"
        collector = server.collect("test/topic")
        server.publish("test/topic", "(hello)")
        assert wait_for(lambda: collector.messages)
        assert collector.messages == [("test/topic", "(hello)", False)]
        assert collector.payloads("test/topic") == ["(hello)"]
        assert collector.payloads("test/other") == []

def test_only_its_own_processes_stop():
    other = subprocess.Popen([sys.executable, *_SLEEP],
        stdout=subprocess.DEVNULL)
    try:
        with MqttServer() as server:
            process = server.start(*_SLEEP)
            assert _ready(server, process)
        assert process.poll() is not None
        assert other.poll() is None
    finally:
        other.kill()
        other.wait(timeout=5)

def test_no_process_stays():
    with pytest.raises(KeyError):
        with MqttServer() as server:
            processes = [server.start(*_SLEEP), server.start(*_SLEEP)]
            assert all(_ready(server, process) for process in processes)
            processes.append(server._server)
            directory = server.directory
            raise KeyError("a test failure")
    assert [process.poll() is not None for process in processes] == [True] * 3
    assert not any(_exists(process.pid) for process in processes)
    assert not directory.exists()

@pytest.mark.parametrize("namespace", [None, "aikotest"])
def test_the_environment_of_a_process(monkeypatch, namespace):
    """With AIKO_NAMESPACE unset, a process has the default namespace"""

    monkeypatch.setenv("AIKO_MQTT_HOST", "other.invalid")
    monkeypatch.setenv("AIKO_MQTT_PORT", "1883")
    if namespace:
        monkeypatch.setenv("AIKO_NAMESPACE", namespace)
    else:
        monkeypatch.delenv("AIKO_NAMESPACE", raising=False)
    monkeypatch.setenv("AIKO_USERNAME", "user")
    script = ("import os, aiko_services\n"
              "for name in sorted(os.environ):\n"
              "    if name.startswith('AIKO_'):\n"
              "        print(f'{name}={os.environ[name]}')\n"
              "from aiko_services.main.utilities import get_namespace\n"
              "print(get_namespace(), os.path.expanduser('~'))\n"
              "print(aiko_services.__file__)\n")
    with MqttServer() as server:
        process = server.start("-c", script,
            AIKO_LOG_MQTT="false", AIKO_NAMESPACE="other", HOME="/other")
        directory = server.directory
        assert process.wait(timeout=30) == 0, server.output(process)
        lines = server.output(process).splitlines()
    assert lines[:-2] == [
        "AIKO_LOG_MQTT=false",
        "AIKO_MQTT_HOST=127.0.0.1",
        f"AIKO_MQTT_PORT={server.port}",
        *([f"AIKO_NAMESPACE={namespace}"] if namespace else [])]
    assert lines[-2] == f"{namespace or 'aiko'} {directory}"
    assert lines[-1].startswith(str(mqtt_server._SOURCE) + os.sep)

def test_a_registrar_uses_the_private_server():
    with MqttServer() as server:
        topic = f"{server.namespace}/service/registrar"
        boot = server.collect(topic)
        process = server.start(*REGISTRAR)
        prefix = f"(primary found {server.namespace}/"
        assert wait_for(lambda: any(payload.startswith(prefix)
            for payload in boot.payloads(topic)), 15), server.output(process)

def test_stop_and_kill():
    with MqttServer() as server:
        stopped = server.start(*_SLEEP)
        stubborn = server.start(*_IGNORE_SIGTERM)
        killed = server.start(*_SLEEP)
        for process in (stopped, stubborn, killed):
            assert _ready(server, process)
        server.stop(stopped)
        server.stop(stubborn, timeout=0.5)
        server.kill(killed)
        assert stopped.returncode == -signal.SIGTERM
        assert stubborn.returncode == -signal.SIGKILL
        assert killed.returncode == -signal.SIGKILL

def test_output_does_not_block_a_process():
    with MqttServer() as server:
        process = server.start("-c", "print('x' * 1000000)")
        assert process.wait(timeout=10) == 0
        assert len(server.output(process)) == 1000001

@pytest.mark.parametrize("keep_retained", [True, False])
def test_the_server_restarts(keep_retained):
    with MqttServer() as server:
        port = server.port
        collector = server.collect("test/#")
        server.publish("test/retained", "(kept)", retain=True)
        assert wait_for(lambda: collector.messages)
        server.stop_server()
        with pytest.raises(OSError):
            socket.create_connection((server.host, port), timeout=1)
        del collector.messages[:]

        server.start_server(keep_retained=keep_retained)
        assert server.port == port
        with pytest.raises(RuntimeError):
            server.start_server()
        server.publish("test/live", "(live)")
        assert wait_for(lambda: "(live)" in collector.payloads())

        later = server.collect("test/#")
        server.publish("test/live", "(last)")
        assert wait_for(lambda: "(last)" in later.payloads())
        assert ("(kept)" in later.payloads()) == keep_retained

def test_a_taken_port_is_retried(monkeypatch):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as other:
        other.bind(("127.0.0.1", 0))
        other.listen()
        taken = other.getsockname()[1]
        ports = [taken, mqtt_server._free_port()]
        monkeypatch.setattr(mqtt_server, "_free_port", lambda: ports.pop(0))
        with MqttServer() as server:
            assert server.port != taken
        assert ports == []

        directories = []
        make_directory = mqtt_server.tempfile.mkdtemp

        def record_directory(**arguments):
            directories.append(make_directory(**arguments))
            return directories[-1]

        monkeypatch.setattr(mqtt_server.tempfile, "mkdtemp", record_directory)
        monkeypatch.setattr(mqtt_server, "_free_port", lambda: taken)
        with pytest.raises(RuntimeError, match="did not start"):
            with MqttServer():
                pass
        assert not os.path.exists(directories[0])

def test_wait_for_has_a_deadline():
    assert wait_for(lambda: 0, timeout=0.1) == 0
    assert wait_for(lambda: "value", timeout=0) == "value"

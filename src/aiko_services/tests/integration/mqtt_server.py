# Aiko Services: a private MQTT server and processes for integration tests
#
# MqttServer is a context manager.  It runs "mosquitto" on a free port of
# 127.0.0.1 (never 1883), with its configuration, log and data in a temporary
# directory.  Each process that it starts gets the private server, and that
# directory as its home, so that a default pathname such as "~/.aiko_services"
# is not that of the user.  On exit, the processes, the server and the
# directory are removed.  Each process is stopped only through its own Popen
# object.
#
# The namespace is the one of the test run.  With AIKO_NAMESPACE unset, the
# processes have it unset too, and use the default "aiko".  This is safe,
# because no other Service uses the private server.
#
# MqttServer
#   host, port, namespace, directory
#   start(*arguments, **variables)  a Python process; returns its Popen
#   stop(process, timeout)          SIGTERM, then SIGKILL after "timeout"
#   kill(process)                   SIGKILL
#   output(process)                 the standard output and error, as text
#   command(), environment()        for a process that a test starts itself
#   stop_server()                   stop "mosquitto"
#   start_server(keep_retained)     start "mosquitto" on the same port
#   publish(topic, payload, retain) returns when the server has the message
#   collect(*topics)                a Collector, subscribed on return
#   close()                         done by the context manager
#
# Collector
#   messages          list of (topic, payload, retained)
#   payloads(topic)   the payloads of all messages, or of one topic
#
# wait_for(condition, timeout)  poll until "condition()" is true
# REGISTRAR                     the arguments that start a Registrar
# requires_mosquitto            skip mark for a test module
#
# Usage
# ~~~~~
#   pytestmark = requires_mosquitto
#
#   with MqttServer() as server:
#       boot = server.collect(f"{server.namespace}/service/registrar")
#       registrar = server.start(*REGISTRAR)
#       assert wait_for(lambda: boot.payloads(), 10), server.output(registrar)

import os
from pathlib import Path
import re
import shutil
import site
import socket
import subprocess
import sys
import tempfile
import threading
import time

import pytest

from aiko_services.main.utilities import get_namespace

mqtt = pytest.importorskip("paho.mqtt.client")

__all__ = [
    "Collector", "MqttServer", "REGISTRAR", "requires_mosquitto", "wait_for"
]

REGISTRAR = ("-c", "from aiko_services.main.registrar import main; main()")

_HOST = "127.0.0.1"
_MOSQUITTO_PATHS = ["/opt/homebrew/sbin", "/usr/local/sbin", "/usr/sbin"]
_PORT_ATTEMPTS = 5
_RUNNING = re.compile(rb"mosquitto version \S+ running")
_SOURCE = Path(__file__).resolve().parents[3]    # the directory of the package
_TIMEOUT = 10.0                                  # seconds

def _mosquitto_path():
    path = shutil.which("mosquitto")
    if not path:
        for directory in _MOSQUITTO_PATHS:
            candidate = os.path.join(directory, "mosquitto")
            if os.access(candidate, os.X_OK):
                return candidate
    return path

_MOSQUITTO = _mosquitto_path()
requires_mosquitto = pytest.mark.skipif(
    not _MOSQUITTO, reason="mosquitto not installed")

def wait_for(condition, timeout=_TIMEOUT):
    """Poll until condition() is true; its last value after "timeout" s"""

    deadline = time.monotonic() + timeout
    while True:
        value = condition()
        if value or time.monotonic() >= deadline:
            return value
        time.sleep(0.02)

def _free_port():
    while True:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind((_HOST, 0))
            port = sock.getsockname()[1]
        if port != 1883:
            return port

def _stop_process(process, timeout=5.0):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5.0)

def _connect(port, topics=(), on_message=None):
    """A connected MQTT client, subscribed to "topics" on return"""

    ready = threading.Event()
    client = mqtt.Client()

    def on_connect(client, userdata, flags, result_code):
        if topics:
            client.subscribe([(topic, 1) for topic in topics])
        else:
            ready.set()

    client.on_connect = on_connect
    client.on_subscribe = lambda *arguments: ready.set()
    client.on_message = on_message
    client.connect(_HOST, port, 60)
    client.loop_start()
    if not ready.wait(_TIMEOUT):
        _disconnect(client)
        raise RuntimeError(f"No answer from the MQTT server on port {port}")
    return client

def _disconnect(client):
    client.disconnect()
    client.loop_stop()

class Collector:
    """The messages that arrive on some topics of the private server"""

    def __init__(self, port, topics):
        self.messages = []                        # (topic, payload, retained)
        self._client = None
        self._port = port
        self._topics = topics
        self._open()

    def _on_message(self, client, userdata, message):
        self.messages.append((message.topic,
            message.payload.decode(errors="replace"), bool(message.retain)))

    def _open(self):
        self._client = _connect(self._port, self._topics, self._on_message)

    def _close(self):
        if self._client:
            _disconnect(self._client)
            self._client = None

    def payloads(self, topic=None):
        return [payload for message_topic, payload, _ in list(self.messages)
                if topic is None or message_topic == topic]

class MqttServer:
    """A private MQTT server, its namespace and the processes that use it"""

    host = _HOST

    def __init__(self):
        self.namespace = get_namespace()
        self.directory = None
        self.port = None
        self._collectors = []
        self._outputs = {}                        # Popen: output file path
        self._server = None
        self._server_count = 0

    def __enter__(self):
        self.directory = Path(tempfile.mkdtemp(prefix="aiko_mqtt_"))
        try:
            for attempt in range(1, _PORT_ATTEMPTS + 1):
                self.port = _free_port()
                try:
                    self._start_mosquitto()
                    break
                except RuntimeError:              # the port can be taken
                    if attempt == _PORT_ATTEMPTS:
                        raise
        except BaseException:
            self.close()
            raise
        return self

    def __exit__(self, exception_type, exception, traceback):
        self.close()

    def close(self):
        try:
            for process in self._outputs:
                _stop_process(process)
            for collector in self._collectors:
                collector._close()
            self._collectors = []
        finally:
            try:
                self.stop_server()
            finally:
                if self.directory:
                    shutil.rmtree(self.directory, ignore_errors=True)

    def _start_mosquitto(self):
        configuration = self.directory / "mosquitto.conf"
        configuration.write_text(
            f"listener {self.port} {_HOST}\n"
            "allow_anonymous true\n"
            "persistence true\n"
            f"persistence_location {self.directory}{os.sep}\n")
        self._server_count += 1
        log = self.directory / f"mosquitto_{self._server_count}.log"
        with open(log, "wb") as log_file:
            self._server = subprocess.Popen(
                [_MOSQUITTO, "-c", str(configuration)],
                stdin=subprocess.DEVNULL, stdout=log_file,
                stderr=subprocess.STDOUT)

        # A connection test can reach another process that holds the port.
        # Only the log shows that this server is the one that listens.  Its
        # first line can be "running mosquitto as user", which is too early
        def settled():
            return self._server.poll() is not None  \
                or _RUNNING.search(log.read_bytes())

        if not wait_for(settled) or self._server.poll() is not None:
            _stop_process(self._server)
            self._server = None
            raise RuntimeError(f"mosquitto did not start on port {self.port}: "
                               f"{log.read_text(errors='replace')}")

    def start_server(self, keep_retained=True):
        """Start the stopped server again; open Collectors subscribe again"""

        if self._server:
            raise RuntimeError("The MQTT server is running")
        if not keep_retained:
            database = self.directory / "mosquitto.db"
            if database.exists():
                database.unlink()
        self._start_mosquitto()
        for collector in self._collectors:
            collector._open()

    def stop_server(self):
        """Stop the server.  Its retained messages are saved"""

        for collector in self._collectors:
            collector._close()
        if self._server:
            _stop_process(self._server)
            self._server = None

    def command(self, *arguments):
        return [sys.executable, *arguments]

    def environment(self, **variables):
        """The environment of a process that uses this server"""

        environment = {name: value for name, value in os.environ.items()
                       if not name.startswith("AIKO_")}
        environment.update(
            PYTHONPATH=str(_SOURCE), PYTHONUNBUFFERED="1",
            PYTHONUSERBASE=site.getuserbase(), **variables)
        environment.update(AIKO_MQTT_HOST=_HOST,
            AIKO_MQTT_PORT=str(self.port), HOME=str(self.directory))
        environment.pop("AIKO_NAMESPACE", None)
        if "AIKO_NAMESPACE" in os.environ:
            environment["AIKO_NAMESPACE"] = self.namespace
        return environment

    def start(self, *arguments, **variables):
        """Run "python arguments" with "variables" added to its environment.
        The host, port, namespace and home directory cannot be replaced"""

        output = self.directory / f"process_{len(self._outputs) + 1}.log"
        with open(output, "wb") as output_file:
            process = subprocess.Popen(self.command(*arguments),
                cwd=self.directory, env=self.environment(**variables),
                stdin=subprocess.DEVNULL, stdout=output_file,
                stderr=subprocess.STDOUT)
        self._outputs[process] = output
        return process

    def stop(self, process, timeout=5.0):
        _stop_process(process, timeout)

    def kill(self, process):
        process.kill()
        process.wait(timeout=5.0)

    def output(self, process):
        return self._outputs[process].read_text(errors="replace")

    def publish(self, topic, payload, retain=False):
        client = _connect(self.port)
        try:
            information = client.publish(topic, payload, qos=1, retain=retain)
            information.wait_for_publish(_TIMEOUT)
            if not information.is_published():
                raise RuntimeError(f"Message not published: {topic}")
        finally:
            _disconnect(client)

    def collect(self, *topics):
        collector = Collector(self.port, topics)
        self._collectors.append(collector)
        return collector

# Aiko Services tests: an Actor that is not registered, with a real server
# ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
# HyperSpace uses a Storage Actor that is not registered.  It has no topic
# path, so no client can send a function call to it.
#
# Usage
# ~~~~~
# pytest src/aiko_services/tests/integration/test_unregistered_actor_mqtt.py

import time

import pytest

from aiko_services.tests.integration.mqtt_server import (
    MqttServer, requires_mosquitto, wait_for
)

pytestmark = requires_mosquitto

HYPERSPACE = """
import os
from aiko_services.main import *
from aiko_services.main import event
from aiko_services.main.hyperspace import HyperSpaceImpl, PROTOCOL
from aiko_services.main.storage.storage_file import StorageFileImpl

os.makedirs("hyperspace", exist_ok=True)
os.chdir("hyperspace")
StorageFileImpl.initialize()
hyperspace = compose_instance(HyperSpaceImpl,
    actor_args("hyperspace", None, None, PROTOCOL, ["ec=true"]))
hyperspace.create("example")

def show():
    if aiko.connection.is_connected(ConnectionState.TRANSPORT):
        print("ENTRIES", sorted(name for name in os.listdir(".")
            if name != ".root" and not name.startswith("_")), flush=True)
        print("LOG_LEVEL", hyperspace.storage.share["log_level"], flush=True)

event.add_timer_handler(show, 0.2)
aiko.process.run()
"""

@pytest.fixture
def server():
    with MqttServer() as mqtt_server:
        yield mqtt_server

def test_a_client_cannot_call_an_unregistered_actor(server):
    process = server.start("-c", HYPERSPACE)
    assert wait_for(lambda: "ENTRIES ['example']" in server.output(process),
        10), server.output(process)

    server.publish("None/in", "(destroy example)")
    server.publish("None/control", "(update log_level DEBUG)")
    time.sleep(1.0)

    lines = server.output(process).splitlines()
    assert [line for line in lines if line.startswith("ENTRIES")][-1] ==  \
        "ENTRIES ['example']", server.output(process)
    assert [line for line in lines if line.startswith("LOG_LEVEL")][-1] !=  \
        "LOG_LEVEL DEBUG"
    assert process.poll() is None

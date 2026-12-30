# Aiko Services tests: the Recorder with a real MQTT server
# ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
# What depends on how the server sends messages.  A double cannot show it.
#
# Usage
# ~~~~~
# pytest src/aiko_services/tests/integration/test_recorder_mqtt.py

import pytest

from aiko_services.tests.integration.mqtt_server import (
    MqttServer, requires_mosquitto, wait_for
)

pytestmark = requires_mosquitto

# Runs a Recorder for each filter in the arguments, and shows its records
RECORDER = """
import sys
from aiko_services.main import *
from aiko_services.main import event
from aiko_services.main.recorder import *

init_args = actor_args(SERVICE_TYPE, None, None, PROTOCOL, ["ec=true"])
init_args["topic_path_filter"] = sys.argv[1]
recorder = compose_instance(RecorderImpl, init_args)
for topic_filter in sys.argv[2:]:
    recorder.record_start(topic_filter)

def show():
    connected = aiko.connection.is_connected(ConnectionState.TRANSPORT)
    for topic in recorder.lru_cache:
        name = topic.partition("/")[2]
        print("RECORDS", name, recorder.get_records(topic), flush=True)
    print("CONNECTED" if connected else "WAIT", flush=True)

event.add_timer_handler(show, 0.2)
aiko.process.run()
"""

@pytest.fixture
def server():
    with MqttServer() as mqtt_server:
        yield mqtt_server

def shown(server, recorder, line):
    return wait_for(
        lambda: line in server.output(recorder).splitlines(), 10)

@pytest.mark.parametrize("filters", [
    ("+/+/+/log", "a/+/+/log"), ("a/1/0/log", "a/+/+/log", "+/+/+/log"),
    ("+/1/0/log", "a/#")])
def test_overlapping_filters_record_a_message_one_time(server, filters):
    """Mosquitto sends a copy for each subscription that agrees"""

    filters = [f"{server.namespace}/{name}" for name in filters]
    recorder = server.start("-c", RECORDER, *filters)
    assert shown(server, recorder, "CONNECTED"), server.output(recorder)

    texts = [f"text {number}" for number in range(20)]
    for text in [*texts, "end"]:
        server.publish(f"{server.namespace}/a/1/0/log", text)

    assert shown(server, recorder,
        f"RECORDS a/1/0/log {[*texts, 'end']}"), server.output(recorder)

def test_a_message_that_is_not_text_does_not_stop_the_recorder(server):
    recorder = server.start("-c", RECORDER, f"{server.namespace}/+/+/+/log")
    assert shown(server, recorder, "CONNECTED"), server.output(recorder)

    server.publish(f"{server.namespace}/a/1/0/log", b"\xff\xfe\x00")
    server.publish(f"{server.namespace}/a/1/0/log", "text")

    assert shown(server, recorder,
        "RECORDS a/1/0/log " + str([b"\xff\xfe\x00", "text"])),  \
        server.output(recorder)
    assert recorder.poll() is None

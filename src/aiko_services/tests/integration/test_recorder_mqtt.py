# Aiko Services tests: the Recorder with a real MQTT server
# ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
# What depends on how the server sends messages.  A double cannot show it.
#
# Usage
# ~~~~~
# pytest src/aiko_services/tests/integration/test_recorder_mqtt.py

import signal
import time

import pytest

from aiko_services.main.utilities import get_hostname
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

# Runs the Recorder as its command does, with its store in "store"
STORE = ("-c", "from aiko_services.main.recorder import main; main()",
         "--store", "file:store", "--storage_free", "0")

# Writes a store with many records: SOURCE COUNT TEXT
FILL = """
import sys
from aiko_services.main.recorder import open_store

store = open_store("file:store")["record_store"]
source, count, text = sys.argv[1:]
for number in range(int(count)):
    store.add("log", source, f"{number} {text}")
assert store.close()
"""

# Reads one reply, and shows how much of it arrived
READER = """
from aiko_services.main import *
from aiko_services.main import event
from aiko_services.main.response import ResponseReader

def response_handler(response):
    print("REPLY", response.is_complete, len(response.items),
          response.items[-1][3], flush=True)

reader = ResponseReader(response_handler, timeout=20.0)
reader.start()

def ready():
    if aiko.connection.is_connected(ConnectionState.TRANSPORT):
        event.remove_timer_handler(ready)
        print("READY", reader.topic_response, flush=True)

event.add_timer_handler(ready, 0.1)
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

def ready_line(server, process):
    """The value that a process shows after "READY" """

    lines = wait_for(lambda: [line for line in
        server.output(process).splitlines() if line.startswith("READY")], 10)
    assert lines, server.output(process)
    return lines[0].split()[1]

def start_recorder(server, *arguments):
    """The Recorder, and its "in" topic, when it answers"""

    recorder = server.start(*STORE, *arguments)
    topic = f"{server.namespace}/{get_hostname()}/{recorder.pid}/1/in"
    topic_response = f"{server.namespace}/test/1/1/response"
    replies = server.collect(topic_response)

    def answers():
        server.publish(topic, f"(list {topic_response} log (*))")
        return wait_for(replies.payloads, 0.2)
    assert wait_for(answers, 10), server.output(recorder)
    return recorder, topic

def test_a_receiver_that_stops_for_1_s_gets_4096_records(server):
    """Mosquitto drops messages for a slow receiver after about 1,000 of
    them.  4,096 records are 64 messages"""

    source = f"{server.namespace}/a/1/0/log"
    filled = server.start("-c", FILL, source, "4097", "x" * 500)
    assert filled.wait(timeout=20) == 0, server.output(filled)
    _, topic = start_recorder(server)
    reader = server.start("-c", READER)
    topic_response = ready_line(server, reader)

    reader.send_signal(signal.SIGSTOP)
    try:
        server.publish(topic, f"(read {topic_response} log ({source}) * *)")
        time.sleep(1.0)
    finally:
        reader.send_signal(signal.SIGCONT)

    assert wait_for(lambda: "REPLY" in server.output(reader), 15)
    line, = [line for line in server.output(reader).splitlines()
             if line.startswith("REPLY")]
    assert line.split()[:4] == ["REPLY", "True", "4096", "4096"]

@pytest.mark.parametrize("end", ["stop", "kill"])
def test_the_end_of_a_process_is_marked(server, end):
    """From the server itself: it sends "(absent)" for the process"""

    service = server.start("-c", RECORDER, f"{server.namespace}/x/1/0/log")
    recorder, topic = start_recorder(server)
    source = f"{server.namespace}/{get_hostname()}/{service.pid}/0/log"
    assert wait_for(lambda: "CONNECTED" in server.output(service), 10)
    server.publish(source, "text")

    getattr(server, end)(service)

    topic_response = f"{server.namespace}/test/1/1/out"
    replies = server.collect(topic_response)

    def is_marked():
        server.publish(topic, f"(read {topic_response} log ({source}) * *)")
        return wait_for(lambda: any("ended" in payload
            for payload in replies.payloads()), 0.3)
    assert wait_for(is_marked, 10), server.output(recorder)
    time.sleep(0.2)
    assert replies.payloads()[-1].count("ended ended") == 1

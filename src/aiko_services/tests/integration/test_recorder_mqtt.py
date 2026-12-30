# Aiko Services tests: the Recorder with a real MQTT server
# ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
# What depends on how the server sends messages.  A double cannot show it.
#
# Usage
# ~~~~~
# pytest src/aiko_services/tests/integration/test_recorder_mqtt.py

import json
import os
import signal
import time

import pytest

from aiko_services.main.utilities import get_hostname
from aiko_services.tests.integration.mqtt_server import (
    REGISTRAR, MqttServer, requires_mosquitto, wait_for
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

# Percent of the real disk that must be free, for a Recorder that stores.
# The default of the Recorder is 10, and a development host can have less
STORAGE_FREE = os.environ.get("AIKO_TEST_STORAGE_FREE", "3")

# Runs the Recorder as its command does, with its store in "store"
STORE = ("-c", "from aiko_services.main.recorder import main; main()", "run",
         "--store", "file:store", "--storage_free", STORAGE_FREE)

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
        server.output(process).splitlines() if line.startswith("READY ") and
        len(line.split()) == 2 and server.output(process).endswith("\n")], 10)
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

def test_the_free_space_of_the_real_disk(server):
    """More than the disk has, then less, then more: a client changes the
    limit while the Recorder operates"""

    recorder = server.start(*STORE[:-1], "99")
    states = server.collect(f"{server.namespace}/test/1/1/state")
    source = f"{server.namespace}/{get_hostname()}/{recorder.pid}"

    def state(expected):
        def is_expected():
            server.publish(f"{source}/1/control", "(share "
                f"{server.namespace}/test/1/1/state 0 (storage.state))")
            return wait_for(lambda: [payload for payload in states.payloads()
                if "storage.state" in payload][-1:] ==
                    [f"(add storage.state {expected})"], 0.3)
        return wait_for(is_expected, 10)

    assert state("stopped"), server.output(recorder)
    for limit, expected in ((STORAGE_FREE, "storing"), ("99", "stopped")):
        server.publish(
            f"{source}/1/control", f"(update storage_free {limit})")
        assert state(expected), server.output(recorder)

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

    def is_shown():                                  # the complete line
        output = server.output(reader)
        return "REPLY" in output and output.endswith("\n")
    assert wait_for(is_shown, 15), server.output(reader)
    line, = [line for line in server.output(reader).splitlines()
             if line.startswith("REPLY")]
    assert line.split()[:4] == ["REPLY", "True", "4096", "4096"]

@pytest.mark.parametrize("kind", ["service", "registrar"])
@pytest.mark.parametrize("end", ["stop", "kill"])
def test_the_end_of_a_process_is_marked(server, end, kind):
    """From the server itself: it sends "(absent)" for the process, and
    "(primary absent)" for the primary Registrar"""

    if kind == "service":
        service = server.start("-c", RECORDER, f"{server.namespace}/x/1/0/log")
        assert wait_for(lambda: "CONNECTED" in server.output(service), 10)
    else:
        boot = server.collect(f"{server.namespace}/service/registrar")
        service = server.start(*REGISTRAR)
        assert wait_for(lambda: any("found" in payload
            for payload in boot.payloads()), 10), server.output(service)
    recorder, topic = start_recorder(server)
    source = f"{server.namespace}/{get_hostname()}/{service.pid}/0/log"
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

# The command -------------------------------------------------------------- #

COMMAND = STORE[:2]

# A shell makes the processes that it starts with "&" ignore Ctrl-C, and a
# test can be one of these
CTRL_C = ("-c", "import signal; signal.signal(signal.SIGINT, "
          f"signal.default_int_handler); {COMMAND[1]}")

def shown_lines(server, process):
    return [line.rpartition(" ")[2]
            for line in server.output(process).splitlines()]

def test_the_command_with_a_registrar(server):
    """Discovery, "read", "read -f", "list" and "exit", as a person uses
    them.  The records are there after the Recorder starts again"""

    boot = server.collect(f"{server.namespace}/service/registrar")
    registrar = server.start(*REGISTRAR)
    assert wait_for(lambda: any("found" in payload
        for payload in boot.payloads()), 10), server.output(registrar)
    recorder, _ = start_recorder(server)
    source = f"{server.namespace}/a/1/0/log"
    for number in range(5):
        server.publish(source, f"text {number}")

    follow = server.start(*CTRL_C, "read", "-f", "-n", "2", source)
    assert wait_for(lambda: len(shown_lines(server, follow)) == 2, 10),  \
        server.output(follow)
    server.publish(source, "text 5")
    assert wait_for(lambda: shown_lines(server, follow) == ["3", "4", "5"],
        5), server.output(follow)
    follow.send_signal(signal.SIGINT)
    assert follow.wait(timeout=5) == 0, server.output(follow)

    leave = server.start(*COMMAND, "exit")
    assert leave.wait(timeout=10) == 0, server.output(leave)
    assert recorder.wait(timeout=10) == 0, server.output(recorder)
    missing = server.start(*COMMAND, "read", "-t", "1")
    assert missing.wait(timeout=10) == 1
    assert "no Recorder answered" in server.output(missing)

    start_recorder(server)
    for arguments, expected in (
        (["read", source], list("012345")), (["list", source], None)):
        process = server.start(*COMMAND, *arguments)
        assert process.wait(timeout=10) == 0, server.output(process)
        if expected:
            assert shown_lines(server, process) == expected
        else:
            assert source in server.output(process)

def test_no_mqtt_server(server):
    server.stop_server()
    process = server.start(*COMMAND, "read", "-t", "1")
    assert process.wait(timeout=30) == 1
    assert "no connection to the MQTT server" in server.output(process)

WRITER = """
import sys, time
from aiko_services.main import *
from aiko_services.main import recorder
from aiko_services.main import record_store

record_store.record_store_args.__defaults__ = (4096, False)
store = recorder.open_store("file:store")["record_store"]
for number in range(int(sys.argv[1])):
    store.add("log", "a/b/1/0/log", f"text {number}")
    if number % 20 == 0:
        store.flush()
        time.sleep(0.02)
assert store.close()
"""

def test_follow_while_files_close(server):
    """"read -b -f" has no lock.  It goes to each next file, and gives each
    record one time"""

    first = server.start("-c", WRITER, "1")
    assert first.wait(timeout=10) == 0, server.output(first)
    follow = server.start(*COMMAND, "read", "-b", "-f", "--store",
        "file:store", "a/+/+/+/log", "--json")
    assert wait_for(lambda: server.output(follow), 10)

    writer = server.start("-c", WRITER, "3000")
    assert writer.wait(timeout=60) == 0, server.output(writer)

    expected = [f"text {number}" for number in (0, *range(3000))]
    def texts():
        return [json.loads(line)["text"]
                for line in server.output(follow).splitlines()]
    assert wait_for(lambda: len(server.output(follow).splitlines()) >=
        len(expected), 10)
    assert texts() == expected
    assert len(list((server.directory / "store/log").glob("*.index"))) > 20
    assert writer.returncode == 0 and follow.poll() is None

def test_the_recorder_after_a_kill(server):
    """The proof of Epic E3: the records from before the kill, one "abrupt
    stop" line, and a "doctor" that shows a WARNING and no FAULT"""

    boot = server.collect(f"{server.namespace}/service/registrar")
    server.start(*REGISTRAR)
    assert wait_for(lambda: any("found" in payload
        for payload in boot.payloads()), 10)
    source = f"{server.namespace}/a/1/0/log"
    recorder, _ = start_recorder(server)
    server.publish(source, "before")
    time.sleep(1.5)                                  # the write period is 1 s
    server.kill(recorder)
    start_recorder(server)

    read = server.start(*COMMAND, "read", source)
    assert read.wait(timeout=10) == 0, server.output(read)
    output = server.output(read)
    assert "before" in output and output.count("-- abrupt stop --") == 1
    def doctor():
        process = server.start(
            *COMMAND, "doctor", "--store", "file:store", "--json")
        assert process.wait(timeout=15) in (0, 1, 2)
        return json.loads(server.output(process).splitlines()[-1])
    report = doctor()
    results = {(check["area"], check["result"]) for check in report["checks"]
               if "limit is" not in check["text"]}   # the disk of this host
    assert ("Stops", "WARNING") in results, report
    assert "FAULT" not in [result for _, result in results], report
    assert ("Recorder", "WARNING") not in results, report

# Aiko Services tests: the Recorder with its store
# ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
# Records go to the disk, and are there after a start.  The contract is in
# documentation/concepts/recorder.md, "Specification".  Each store is in a
# temporary directory.  A process is necessary for signals and for the lock
# only, and no test uses an MQTT server.
#
# Usage
# ~~~~~
# pytest src/aiko_services/tests/unit/test_recorder_restore.py

from collections import namedtuple
import os
import shutil
import signal
import subprocess
import sys
import time

import pytest

import aiko_services as aiko
from aiko_services.main import MESSAGE_IGNORED, ec_item_name
from aiko_services.main import record_store as record_store_module
from aiko_services.main import recorder as recorder_module
from aiko_services.main.record_store import read_line
from aiko_services.main.recorder import RecorderImpl, open_store
from aiko_services.main.utilities import parse
from aiko_services.tests.unit.test_record_store import Faulty
from aiko_services.tests.unit.test_recorder import FakeECProducer

# Percent of the real disk that must be free, for the tests that write to it
STORAGE_FREE = os.environ.get("AIKO_TEST_STORAGE_FREE", "3")

A = "aikotest/host/1/0/log"
B = "aikotest/host/2/0/log"
LOGS = "aikotest/+/+/+/log"

Usage = namedtuple("Usage", "total used free")

@pytest.fixture
def disk(monkeypatch):
    """The free space, in percent"""

    disk = {"free": 50}
    monkeypatch.setattr(shutil, "disk_usage",
        lambda _: Usage(100, 100 - disk["free"], disk["free"]))
    return disk

@pytest.fixture
def host(monkeypatch):
    """The disk of the store, which can give errors"""

    faulty = Faulty()
    monkeypatch.setattr(record_store_module, "Host", lambda: faulty)
    return faulty

@pytest.fixture
def start(tmp_path, monkeypatch, disk, host):
    """start() is a start of the Recorder with its store in this directory,
    and stop() is a normal stop.  The timers do not run by themselves"""

    monkeypatch.chdir(tmp_path)                 # the test returns from it
    monkeypatch.setattr(record_store_module, "LOCK_TIMEOUT", 0.0)
    recorders = []

    def make(directory=tmp_path / "store", store=True, **arguments):
        init_args = {
            **aiko.service_args("recorder", protocol="r:1"),
            "topic_path_filter": LOGS, **arguments}
        if store:
            init_args.update(open_store(f"file:{directory}"))
        actor = aiko.compose_instance(RecorderImpl, init_args)
        actor.ec_producer = FakeECProducer(actor.share)
        recorders.append(actor)
        actor._restore_timer()
        return actor
    yield make
    for actor in recorders:
        actor.close_store()

def deliver(actor, topic, *payloads):
    for payload in payloads:
        if isinstance(payload, str):
            payload = payload.encode()
        actor._message_handler(None, topic, payload)

def words(directory=".", name="log/0"):
    with open(os.path.join(directory, name), "rb") as file:
        return [line.values[0] if line.word == "mark" else line.word
                for line in map(read_line, file.read().split(b"\n")[:-1])]

def metric(actor, name):
    actor._publish_timer()
    return actor.share["metrics"][name]

# T3.3: write and restore -------------------------------------------------- #

def test_records_are_there_after_a_start(start):
    actor = start()
    deliver(actor, A, "one", "two\n(three)", b"\xff\x00")
    deliver(actor, B, "four")
    assert metric(actor, "pending") > 0
    actor._write_timer()
    assert metric(actor, "pending") == 0
    actor.close_store()
    assert words() == ["record", "record", "binary", "record", "stop"]

    actor = start()

    assert actor.get_records(A) == ["one", "two\n(three)", b"\xff\x00"]
    assert actor.get_records(B) == ["four"]
    assert list(actor.lru_cache) == [A, B]           # the newest is last
    assert actor.share["lru_cache"] == {A: "binary: 2 bytes", B: "four"}
    assert actor.share["metrics"]["topics"] == 2
    assert actor.share["metrics"]["records"] == 0    # from this process only

    deliver(actor, A, "five")
    assert actor.get_records(A)[-2:] == [b"\xff\x00", "five"]

def test_a_record_before_the_restore_timer_is_after_the_earlier_ones(
    start, monkeypatch):

    actor = start()
    deliver(actor, A, "earlier")
    actor.close_store()
    with monkeypatch.context() as context:
        timer = RecorderImpl._restore_timer
        context.setattr(RecorderImpl, "_restore_timer", lambda self: None)
        actor = start()
        context.setattr(RecorderImpl, "_restore_timer", timer)
        assert actor.share["storage"]["state"] == "restoring"
        deliver(actor, A, "later")
    assert actor.get_records(A) == ["earlier", "later"]

def test_the_restore_at_start_has_a_bound(start, monkeypatch):
    monkeypatch.setattr(record_store_module.record_store_args,
        "__defaults__", (400, False))                # a file has 4 records
    actor = start()
    deliver(actor, B, "old")
    deliver(actor, A, *(f"text {index}" for index in range(80)))
    for index in range(9):
        deliver(actor, f"aikotest/host/9/{index}/log", "text")
    actor.close_store()
    assert len(os.listdir("log")) > 2 * 12           # with each index
    opened = set()
    pieces_at = record_store_module._Sequence._pieces_at
    monkeypatch.setattr(record_store_module._Sequence, "_pieces_at",
        lambda self, name, offsets:
            self._kind == "log" and opened.add(name) or
            pieces_at(self, name, offsets))

    actor = start(lru_cache_size=20, ring_buffer_size=99)

    assert 0 < len(opened) <= recorder_module.RESTORE_FILES == 8
    assert actor.get_records(A)[-1] == "text 79"
    assert "text 0" not in actor.get_records(A)      # it stays in the store
    assert actor.get_records(B) == []
    assert "old" in [record.payload for record in actor._store.read("log")]

    actor.close_store()
    actor = start(lru_cache_size=2, ring_buffer_size=3)
    assert len(actor.lru_cache) == 2
    assert actor.share["metrics"]["evicted"] == 0

def test_a_topic_that_is_not_recorded_is_not_restored(start):
    actor = start()
    deliver(actor, A, "text")
    actor.close_store()

    actor = start(topic_path_filter=B)
    assert actor.get_records(A) == []

def test_only_log_topics_go_to_the_store(start):
    actor = start(topic_path_filter="aikotest/#")
    deliver(actor, "aikotest/host/1/1/out", "(text)")
    deliver(actor, A, "text")

    assert actor.get_records("aikotest/host/1/1/out") == ["(text)"]
    assert [record.source for record in actor._store.read("log")] == [A]
    assert metric(actor, "not_stored") == 0

def test_a_topic_with_a_dot(start):
    """A host name can have dots, and the name of a shared variable has two
    parts at most, so a dot in the topic is "%2E" there"""

    topic = "aikotest/host.example.lan/1/0/log"
    actor = start(lru_cache_size=1)
    actor.ec_producer = aiko.compose_instance(
        aiko.ECProducerImpl, aiko.ec_producer_args(actor, actor.share))
    actor.ec_producer.add_handler(actor._ec_producer_change_handler)
    deliver(actor, topic, "one", "two")
    assert actor.share["lru_cache"] == {topic: "two"}
    actor.ec_producer.update(ec_item_name("lru_cache", topic), "x")
    assert actor.share["lru_cache"] == {topic: "two"}
    deliver(actor, A, "three")                       # it evicts the topic

    assert list(actor.share["lru_cache"]) == [A]
    assert actor.share["metrics"]["records"] == 3
    assert [record.payload for record in actor._store.read("log")] ==  \
        ["one", "two", "three"]

def test_a_message_that_no_filter_matches_is_ignored(start):
    """A joined subscription can be wider than the filters"""

    actor = start()
    for topic, payload, expected in (
        (A, "text", None), ("aikotest/host/1/0/out", "text", MESSAGE_IGNORED),
        ("aikotest/host/9/0/state", "(absent)", None),
        ("aikotest/host/9/0/state", "(other)", MESSAGE_IGNORED)):
        assert actor._message_handler(
            aiko.aiko, topic, payload.encode()) == expected

    before = actor._state_of("metrics.messages_ignored")
    aiko.aiko.process.message_counts["ignored"] += 1
    try:
        actor._publish_timer()
        assert actor.share["metrics"]["messages_ignored"] == before + 1
    finally:
        aiko.aiko.process.message_counts["ignored"] -= 1

def test_low_space_stops_storage_and_starts_it_again(start, disk):
    actor = start()
    deliver(actor, A, "one")
    actor._write_timer()
    assert actor.share["storage"]["state"] == "storing"

    actor._ec_producer_change_handler("update", "storage_free", "60")
    assert actor.share["storage"]["state"] == "stopped"
    deliver(actor, A, "two", "three")
    actor._write_timer()
    assert metric(actor, "not_stored") == 2
    assert actor.get_records(A) == ["one", "two", "three"]

    disk["free"] = 70
    actor._write_timer()
    assert actor.share["storage"]["state"] == "storing"
    deliver(actor, A, "four")
    expected = [("one", None), (2, "absent"), ("four", None)]
    assert [(record.payload, record.flag)
            for record in actor._store.read("log")] == expected
    actor.close_store()

    actor = start()                                  # also after a start
    assert [(record.payload, record.flag)
            for record in actor._store.read("log")] == expected

def test_a_long_stop_of_storage_has_a_bound(start, disk, monkeypatch):
    """The numbers that are used without a record have a maximum"""

    monkeypatch.setattr(record_store_module, "NUMBERS_SKIPPED", 10)
    actor = start()
    deliver(actor, A, "one")
    disk["free"] = 1
    for _ in range(3):
        actor._write_timer()
        deliver(actor, A, *["text"] * 10)
    assert metric(actor, "not_stored") == 30
    disk["free"] = 50
    actor._write_timer()
    deliver(actor, A, "two")
    assert [record.payload for record in actor._store.read("log")] ==  \
        ["one", 10, "two"]

@pytest.mark.parametrize("name", ["write", "flush", "flush_paths"])
def test_a_disk_fault_does_not_stop_the_recorder(start, host, name):
    actor = start()
    deliver(actor, A, "one")
    actor._write_timer()

    host.fail.add(name)
    if name == "flush_paths":                        # only for a new file
        actor._store._sequences["log"]._close_file()
    deliver(actor, A, "two", "three")
    actor._write_timer()
    assert actor.share["storage"]["state"] == "fault"
    assert metric(actor, "pending") == 2
    assert actor.get_records(A) == ["one", "two", "three"]

    host.fail.clear()
    actor._write_timer()
    assert actor.share["storage"]["state"] == "storing"
    assert (metric(actor, "pending"), metric(actor, "not_stored")) == (0, 0)
    assert [record.payload for record in actor._store.read("log")] ==  \
        ["one", "two", "three"]

def test_a_long_disk_fault_has_a_bound(start, host, monkeypatch):
    monkeypatch.setattr(record_store_module, "PENDING_LINES", 10)
    actor = start()
    deliver(actor, A, "one")
    host.fail.add("write")
    deliver(actor, A, *map(str, range(25)))
    actor._write_timer()

    assert (metric(actor, "pending"), metric(actor, "not_stored")) == (10, 15)

def test_reports_of_a_fault_have_a_limited_rate(start, host, monkeypatch):
    """The Recorder records its own log"""

    actor = start()
    texts = []
    monkeypatch.setattr(actor.logger, "warning", texts.append)
    for _ in range(5):
        deliver(actor, A, "text")
        host.fail.add("write")
        actor._write_timer()
        host.fail.clear()
        actor._write_timer()

    assert len(texts) == 1 and "error" in texts[0] and "test" in texts[0]

def test_a_disk_that_gives_no_store(start, tmp_path):
    """The Recorder operates in memory, and shows why"""

    (tmp_path / "file").write_text("not a directory")
    actor = start(tmp_path / "file" / "store")
    deliver(actor, A, "one")

    assert actor.share["storage"]["state"] == "fault"
    assert actor.get_records(A) == ["one"]
    assert metric(actor, "not_stored") == 1

def test_no_store_operates_as_before(start, tmp_path):
    actor = start(store=False)
    deliver(actor, A, "one")

    assert actor.share["storage"] == {"state": "none"}
    assert actor.get_records(A) == ["one"]
    assert actor.share["lru_cache"] == {A: "one"}
    assert "not_stored" not in actor.share["metrics"]
    assert os.listdir(tmp_path) == []

def test_a_bad_source_is_not_stored(start):
    actor = start()
    deliver(actor, f"aikotest/{'x' * 300}/1/0/log", "text")
    assert metric(actor, "not_stored") == 1

def test_the_store_is_private(start, tmp_path):
    actor = start()
    deliver(actor, A, "text")
    store = tmp_path / "store"
    assert store.stat().st_mode & 0o777 == 0o700
    assert (store / "lock").stat().st_mode & 0o777 == 0o600
    assert (store / "log/0").stat().st_mode & 0o777 == 0o600

def test_no_client_reaches_the_storage(start):
    """An Actor that is not registered subscribed to "None/in".  A client
    could send it "(destroy log)" """

    start()
    assert "None/in" not in aiko.process._message_handlers
    assert "None/control" not in aiko.process._message_handlers

def test_a_change_of_write_period_moves_the_timer(start, monkeypatch):
    calls = []
    monkeypatch.setattr(aiko.event, "add_timer_handler",
        lambda handler, period, immediate=False:
            calls.append((handler, period)))
    monkeypatch.setattr(aiko.event, "remove_timer_handler",
        lambda handler: calls.append((handler, None)))
    actor = start()
    calls.clear()

    actor._ec_producer_change_handler("update", "write_period", "0.5")
    actor._ec_producer_change_handler("update", "write_period", "nan")
    actor._ec_producer_change_handler("update", "write_period", "0.01")

    assert calls ==  \
        [(actor._write_timer, None), (actor._write_timer, 0.5)]
    assert actor.share["write_period"] == 0.5

def test_a_copy_of_a_store_is_refused(start, tmp_path):
    actor = start()
    deliver(actor, A, "text")
    actor.close_store()
    shutil.copytree(tmp_path / "store", tmp_path / "copy", symlinks=True)
    before = words(tmp_path / "store")

    with pytest.raises(ValueError, match="ln -sfn"):
        start(tmp_path / "copy")

    assert not record_store_module.is_store_locked(tmp_path / "copy/lock")
    assert words(tmp_path / "store") == before

def test_a_moved_store_operates_after_root_is_changed(start, tmp_path):
    actor = start()
    deliver(actor, A, "one")
    actor.close_store()
    os.rename(tmp_path / "store", tmp_path / "moved")
    with pytest.raises(ValueError, match="ln -sfn"):
        start(tmp_path / "moved")

    (tmp_path / "moved/.root").unlink()
    (tmp_path / "moved/.root").symlink_to(tmp_path / "moved")
    actor = start(tmp_path / "moved")
    deliver(actor, A, "two")

    assert actor.get_records(A) == ["one", "two"]
    actor.close_store()
    assert words(tmp_path / "moved") == ["record", "stop", "record", "stop"]

@pytest.mark.parametrize("store_url", ["sqlite:x", "memory:", "file:", "x"])
def test_a_store_that_is_not_a_file(store_url):
    with pytest.raises(ValueError, match="file:DIRECTORY"):
        open_store(store_url)

# Processes ---------------------------------------------------------------- #

# The event loop runs with no MQTT server.  "ready" is after the first record
PROCESS = """
import functools, sys
from aiko_services.main import *
from aiko_services.main import event
from aiko_services.main import recorder

create = recorder.compose_instance
def compose(implementation, init_args):
    actor = create(implementation, init_args)
    if implementation is recorder.RecorderImpl:
        def ready():
            event.remove_timer_handler(ready)
            actor._message_handler(None, "aikotest/a/1/0/log", b"text")
            print("ready", flush=True)
        event.add_timer_handler(ready, 0.0)
    return actor
recorder.compose_instance = compose
aiko.process.run = functools.partial(
    aiko.process.run, mqtt_connection_required=False)
recorder.main()
"""

@pytest.fixture
def run(tmp_path):
    processes = []
    environment = {name: value for name, value in os.environ.items()
                   if not name.startswith("AIKO_")}
    environment.update(AIKO_NAMESPACE="aikotest", AIKO_LOG_MQTT="false",
        AIKO_MQTT_HOST="127.0.0.1", AIKO_MQTT_PORT="9",
        PYTHONPATH=os.pathsep.join(sys.path))

    def start_process(*arguments):
        process = subprocess.Popen(
            [sys.executable, "-c", PROCESS, "run", "--store", "file:store",
             "--storage_free", STORAGE_FREE, *arguments], cwd=tmp_path,
            env=environment, stdin=subprocess.DEVNULL, text=True,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        processes.append(process)
        return process
    yield start_process
    for process in processes:
        if process.poll() is None:
            process.kill()
        process.communicate()

def wait_ready(process):
    lines = []
    for line in process.stdout:
        lines.append(line)
        if line == "ready\n":
            return
    raise AssertionError("".join(lines))

@pytest.mark.parametrize("signal_number", [signal.SIGTERM, signal.SIGINT])
def test_sigterm_is_a_normal_stop(run, tmp_path, signal_number):
    process = run("--write_period", "60")
    wait_ready(process)

    process.send_signal(signal_number)

    output, _ = process.communicate(timeout=20)
    assert process.returncode == 0, output
    assert words(tmp_path / "store") == ["record", "stop"]

def test_a_second_recorder_does_not_start(run, tmp_path):
    first = run()
    wait_ready(first)

    second = run()
    output, _ = second.communicate(timeout=20)
    assert second.returncode == 1
    assert "in use by another process" in output and "ready" not in output

    first.kill()                                     # it releases the lock
    first.wait(timeout=5)
    third = run()
    wait_ready(third)
    third.terminate()
    third.communicate(timeout=20)
    assert words(tmp_path / "store") == ["record", "abrupt", "record", "stop"]

# T3.4: two times ---------------------------------------------------------- #

def test_the_arrival_time_is_stored(start, host):
    """It is from the clock of the Recorder, and not from the text"""

    times = iter(f"2026-12-29T03:15:0{second}.000000+00:00"
                 for second in range(9))
    host.now = lambda: next(times)
    actor = start()
    deliver(actor, A, "2020-01-01T00:00:00.000000+00:00 INFO  CAMERA one")
    deliver(actor, A, "a text with no time")
    actor._write_timer()

    records = actor._store.read("log")

    assert [record.at for record in records] == [
        "2026-12-29T03:15:00.000000+00:00", "2026-12-29T03:15:01.000000+00:00"]

@pytest.mark.parametrize("text", [
    "2026-12-28T17:35:22.897123+00:00 INFO  CAMERA one",  # from a new Service
    "2026-12-29_04:35:22.897 INFO  CAMERA one",           # from an old one
    "  2026-12-28T17:35:22+11:00  INFO", "no time"])
def test_the_time_of_the_sender_stays_in_the_text(start, text):
    actor = start()
    deliver(actor, A, text)
    assert [record.payload for record in actor._store.read("log")] == [text]
    actor.close_store()

    actor = start()
    assert actor.get_records(A) == [text]
    assert actor.share["lru_cache"][A] == text

# T3.6: shared variables --------------------------------------------------- #
#
# The names and values are in documentation/design/recorder/record_form.md,
# section 6.1

@pytest.fixture
def consume(start, monkeypatch):
    """consume(actor) gives a function that sends a message to the "control"
    topic, and gives what a consumer of all variables has then"""

    def attach(actor):
        actor.ec_producer = producer = aiko.compose_instance(
            aiko.ECProducerImpl, aiko.ec_producer_args(actor, actor.share))
        producer.add_handler(actor._ec_producer_change_handler)
        consumer = {}

        class Message:
            subscribe = unsubscribe = lambda self, topic: None

            def publish(self, topic, payload):
                if topic != "consumer":
                    return
                command, parameters = parse(payload)
                if command == "remove":
                    name = parameters[0]
                    for key in list(consumer):
                        if key == name or key.startswith(f"{name}."):
                            del consumer[key]
                elif command in ("add", "update"):
                    consumer[parameters[0]] = parameters[1]
        monkeypatch.setattr(aiko.aiko, "message", Message())

        def send(payload):
            producer._producer_handler(
                aiko.aiko, producer.topic_in, payload)
            return consumer
        send("(share consumer 60 *)")
        return send
    yield attach

def test_each_state(start, host, disk, monkeypatch):
    def state(actor):
        return actor.share["storage"]["state"]

    assert state(start(store=False)) == "none"
    with monkeypatch.context() as context:
        context.setattr(RecorderImpl, "_restore_timer", lambda self: None)
        actor = start()
        assert state(actor) == "restoring"
    actor._restore_timer()
    assert state(actor) == "storing"
    disk["free"] = 9                                 # the default is 10
    actor._write_timer()
    assert state(actor) == "stopped"
    disk["free"] = 10
    actor._write_timer()
    assert state(actor) == "storing"
    host.fail.add("write")
    deliver(actor, A, "text")
    actor._write_timer()
    assert state(actor) == "fault"
    host.fail.clear()
    actor._write_timer()
    assert state(actor) == "storing"

STATE_WRITES = [
    "(update storage.state none)", "(update storage.url file:x)",
    "(update storage.lost 5)", "(update storage.damaged 5)",
    "(remove storage.state)", "(update storage x)", "(remove storage)",
    "(update metrics.records 77)", "(add metrics.pending 77)",
    "(update metrics.not_stored 77)", "(update metrics x)",
    "(remove metrics)", "(update filters (a))", "(remove filters)",
    "(update registrar a/b/1/1)", "(add registrar a/b/1/1)",
    f"(update lru_cache.{A} x)", f"(remove lru_cache.{A})",
    f"(add lru_cache.{B} x)", "(update lru_cache x)", "(remove lru_cache)",
    "(add metrics.other 1)", "(update storage.other x)"]

@pytest.mark.parametrize("payload", STATE_WRITES)
def test_a_write_to_a_state_variable_has_no_effect(start, consume, payload):
    """A consumer has the value in force after it, and not the value of the
    client.  The Recorder also continues to publish"""

    actor = start()
    deliver(actor, A, "one")
    actor._publish_timer()
    send = consume(actor)
    before = dict(send("(share other 0 *)"))
    assert before["storage.state"] == "storing"

    assert send(payload) == before
    assert send(payload) == before                   # and one more time

    deliver(actor, A, "two")
    after = send("(share other 0 *)")
    assert after["metrics.records"] == "2"
    assert after[f"lru_cache.{A}"] == "two"
    assert actor.get_records(A) == ["one", "two"]
    assert actor.share["metrics"]["records"] == 2

@pytest.mark.parametrize("name, values", [
    ("reply_limit", ["0", "65537", "x", "1.5"]),
    ("storage_free", ["-1", "100", "x"]),
    ("write_period", ["0", "0.05", "61", "nan", "inf", "x"]),
    ("lru_cache_size", ["0", "4097"]), ("ring_buffer_size", ["0", "4097"])])
def test_a_parameter_out_of_range(start, consume, name, values):
    """A consumer had the refused value, because the correction was sent
    before it"""

    actor = start()
    send = consume(actor)
    in_force = send("(share other 0 *)")[name]
    for value in values:
        assert send(f"(update {name} {value})")[name] == in_force
    assert send(f"(remove {name})")[name] == in_force

    assert send(f"(update {name} 8)")[name] in ("8", "8.0")
    assert actor.share[name] == 8 == actor._parameter(name)

def test_a_value_that_is_not_available_is_absent(start):
    actor = start(store=False)
    actor._publish_timer()
    assert actor.share["storage"] == {"state": "none"}
    assert sorted(actor.share["metrics"]) == ["evicted", "messages_handled",
        "messages_ignored", "messages_received", "records", "topics"]
    assert "registrar" not in actor.share

    actor = start()
    actor._publish_timer()
    assert sorted(actor.share["storage"]) ==  \
        ["damaged", "lost", "state", "url"]
    actor.registrar_handler_call(
        "found", {"topic_path": "aikotest/host/9/1"})
    actor._publish_timer()
    assert actor.share["registrar"] == "aikotest/host/9/1"
    actor.registrar_handler_call("absent", None)
    actor._publish_timer()
    assert "registrar" not in actor.share

def test_the_damage_that_the_store_found(start, tmp_path):
    actor = start()
    deliver(actor, A, "one", "two", "three")
    actor.close_store()
    path = tmp_path / "store/log/0"
    path.write_bytes(path.read_bytes().replace(b"3:two", b"3:TWO"))
    for name in os.listdir(tmp_path / "store/log"):
        if name != "0":
            (tmp_path / "store/log" / name).unlink()

    actor = start()
    actor._publish_timer()

    assert actor.share["storage"]["damaged"] == 1
    assert actor.share["storage"]["lost"] == 1

def test_the_state_is_published_only_when_it_changes(start):
    actor = start()
    actor._publish_timer()
    actor.ec_producer.updates.clear()
    actor._publish_timer()
    assert actor.ec_producer.updates == []

# T3.8: end marks ---------------------------------------------------------- #

def lines(actor, *sources):
    return [(record.source, record.flag or record.payload)
            for record in actor._store.read("log", list(sources) or None)]

def test_an_absent_makes_an_ended_mark(start):
    """In each source of the process, and in no other one"""

    second = "aikotest/host/1/1/log"
    other = "aikotest/host/11/0/log"
    actor = start()
    for topic in (A, second, B, other):
        deliver(actor, topic, "text")

    deliver(actor, "aikotest/host/1/0/state", "(absent)")

    assert lines(actor, A, second) == [
        (A, "text"), (second, "text"), (A, "ended"), (second, "ended")]
    assert lines(actor, B, other) == [(B, "text"), (other, "text")]
    assert actor.get_records(A) == ["text"]          # a mark is no record
    assert actor.share["metrics"]["records"] == 4

def test_two_processes_with_one_topic_path(start):
    """A host uses a process id again.  Each run has one end mark"""

    actor = start()
    for text in ("one", "two"):
        deliver(actor, A, text)
        deliver(actor, "aikotest/host/1/0/state", "(absent)", "(absent)")
    expected = [(A, "one"), (A, "ended"), (A, "two"), (A, "ended")]
    assert lines(actor) == expected
    actor.close_store()

    actor = start()                                  # also after a start
    deliver(actor, "aikotest/host/1/0/state", "(absent)")
    assert lines(actor) == expected

def test_an_absent_after_an_abrupt_stop_adds_no_second_mark(start):
    actor = start()
    deliver(actor, A, "text")
    deliver(actor, "aikotest/host/1/0/state", "(absent)")
    actor._write_timer()
    for _ in range(2):
        os.close(actor._store_lock)                  # with no stop mark
        actor._store = None
        actor = start()
        deliver(actor, "aikotest/host/1/0/state", "(absent)")
    assert [flag for _, flag in lines(actor)] ==  \
        ["text", "ended", "abrupt", "abrupt"]

def test_an_absent_of_a_process_with_many_sources(start, monkeypatch):
    """Each source is examined before the first mark waits, so the marks do
    not make the next read longer"""

    actor = start()
    sources = [f"aikotest/host/1/s{index}/log" for index in range(200)]
    for source in sources:
        deliver(actor, source, "text")
    waiting = []
    read = actor._store.read
    monkeypatch.setattr(actor._store, "read", lambda *arguments:
        waiting.append(actor._store.waiting()) or read(*arguments))
    deliver(actor, "aikotest/host/1/0/state", "(absent)")
    assert waiting == [0] * len(sources)
    assert [line for line in lines(actor) if line[1] == "ended"] ==  \
        [(source, "ended") for source in sources]

@pytest.mark.parametrize("topic, payload", [
    ("aikotest/host/3/0/state", "(absent)"),         # it has no record
    ("aikotest/host/2/0/state", "(absent)"),         # it is not recorded now
    ("aikotest/host/1/1/state", "(absent)"),         # one Service
    ("aikotest/host/1/0/state", "(update a b)"),
    ("aikotest/host/1/0/log", "(absent)")])
def test_an_absent_of_a_topic_that_is_not_recorded(start, topic, payload):
    actor = start()
    deliver(actor, A, "text")
    deliver(actor, B, "text")
    actor.record_start("aikotest/host/1/0/log")
    actor.record_stop(LOGS)

    deliver(actor, topic, payload)

    assert "ended" not in [flag for _, flag in lines(actor)]

def test_the_end_of_the_primary_registrar(start):
    """Its last will is "(primary absent)", and not "(absent)".  Only the
    Registrar that was the primary gets a mark"""

    actor = start()
    deliver(actor, A, "text")
    deliver(actor, B, "text")
    actor._registrar_handler("absent", None)         # none was found
    assert "ended" not in [flag for _, flag in lines(actor)]

    actor._registrar_handler("found", {"topic_path": "aikotest/host/1/1"})
    assert lines(actor, A) == [(A, "text")]
    actor._registrar_handler("absent", None)
    actor._registrar_handler("absent", None)

    assert lines(actor) == [(A, "text"), (B, "text"), (A, "ended")]
    assert actor._registrar is None

@pytest.mark.parametrize("state", ["stopped", "none"])
def test_no_end_mark_when_nothing_is_stored(start, state):
    actor = start(store=state != "none")
    deliver(actor, A, "text")
    if state == "stopped":
        actor._ec_producer_change_handler("update", "storage_free", "99")
    deliver(actor, "aikotest/host/1/0/state", "(absent)")
    if state == "stopped":
        assert lines(actor) == [(A, "text")]

@pytest.mark.parametrize("topic_filter, expected", [
    ("a/+/+/+/log", "a/+/+/0/state"), ("a/b/1/0/log", "a/b/1/0/state"),
    ("a/#", "a/+/+/0/state"), ("#", "+/+/+/0/state"),
    ("a/b/1/1/#", "a/b/1/0/state"), ("a/b/1/1/+", "a/b/1/0/state"),
    ("a/b/1/1/log/#", "a/b/1/0/state"),
    ("a/+/+/+/out", None), ("a/log", None), ("a/b/1/1/log/x", None)])
def test_the_state_topics_of_a_filter(topic_filter, expected):
    assert recorder_module._state_filter(topic_filter) == expected

def test_the_state_topics_are_in_the_subscriptions(start):
    """With no overlap: a message must arrive one time"""

    actor = start()
    assert sorted(actor._subscriptions) == ["aikotest/+/+/+/log",
                                            "aikotest/+/+/0/state"]
    actor.record_start("aikotest/#")
    assert actor._subscriptions == ["aikotest/#"]
    actor.record_stop("aikotest/#")
    actor.record_stop(LOGS)
    assert actor._subscriptions == []

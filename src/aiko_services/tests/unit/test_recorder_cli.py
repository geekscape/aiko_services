# Aiko Services tests: the command "aiko_recorder"
# ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
# Each option, with "--bootstrap" and through a Recorder.  The Recorder is a
# double that gives the messages of a real reply.  No MQTT server is
# necessary.  test_recorder_mqtt.py runs the complete command.
#
# Usage
# ~~~~~
# pytest src/aiko_services/tests/unit/test_recorder_cli.py

from datetime import datetime, timedelta, timezone
import json
import os

import click
from click.testing import CliRunner
import pytest

import aiko_services as aiko
from aiko_services.main import event
from aiko_services.main import record_store as record_store_module
from aiko_services.main import recorder_cli
from aiko_services.main.recorder import Recorder
from aiko_services.main.recorder_cli import main, parse_time
from aiko_services.main.utilities import generate, get_namespace, parse
from aiko_services.tests.unit.test_recorder_requests import clock
from aiko_services.tests.unit.test_recorder_restore import (
    A, B, deliver, disk, host, start
)

NOW = datetime(2026, 12, 29, 3, 0, tzinfo=timezone.utc)

class Result:
    def __init__(self, result):
        self.status = result.exit_code
        self.error = result.stderr
        self.lines = result.stdout.splitlines()
        self.result = result

@pytest.fixture
def command(tmp_path, monkeypatch):
    try:
        runner = CliRunner(mix_stderr=False)
    except TypeError:                                # from click 8.2
        runner = CliRunner()

    def run(*arguments):
        monkeypatch.chdir(tmp_path)
        return Result(runner.invoke(main, [*map(str, arguments)]))
    return run

# run ---------------------------------------------------------------------- #

@pytest.fixture
def runs(monkeypatch):
    runs = []
    monkeypatch.setattr(recorder_cli, "run_recorder", runs.append)
    monkeypatch.setattr(recorder_cli, "open_store",
        lambda store_url: {"store_url": store_url})
    return runs

@pytest.mark.parametrize("arguments, expected", [
    ([], {}), (["-l", 2, "-r", 3], {
        "lru_cache_size": 2, "ring_buffer_size": 3}),
    (["--lru_cache_size", 2, "--ring_buffer_size", 3], {
        "lru_cache_size": 2, "ring_buffer_size": 3}),
    (["--lru_cache_size=2"], {"lru_cache_size": 2}),
    (["aiko/+/+/+/out"], {"topic_path_filter": "aiko/+/+/+/out"}),
    (["-l", 2, "aiko/#"], {
        "lru_cache_size": 2, "topic_path_filter": "aiko/#"}),
    (["aiko/#", "-r", 3], {
        "ring_buffer_size": 3, "topic_path_filter": "aiko/#"})])
def test_run(command, runs, arguments, expected):
    default = {"lru_cache_size": 128, "ring_buffer_size": 128,
        "topic_path_filter": f"{get_namespace()}/+/+/+/log"}
    result = command("run", *arguments)
    assert result.status == 0, result.result.output
    init_args = runs.pop()
    assert {name: init_args[name] for name in default} ==  \
        {**default, **expected}

def test_the_options_of_the_store(command, runs):
    command("run", "--store", "file:x", "--reply_limit", 7,
        "--write_period", 0.5, "--storage_free", 3)
    init_args = runs.pop()
    assert [init_args[name] for name in ("store_url", "reply_limit",
        "write_period", "storage_free")] == ["file:x", 7, 0.5, 3]
    command("run", "--no_store")
    assert "store_url" not in runs.pop()

@pytest.mark.parametrize("word", ["lst", "stop", "raed"])
def test_an_unknown_word_does_not_start_a_recorder(command, runs, word):
    result = command(word)
    assert result.status == 2 and "No such command" in result.error
    assert runs == []

@pytest.mark.parametrize("arguments", [
    [], ["-l", 2], ["--store", "file:x"], ["aiko/+/+/+/out"]])
def test_there_is_no_default_command(command, runs, arguments):
    result = command(*arguments)
    assert runs == []
    assert "Usage:" in result.result.output + result.error

def test_help_names_no_default_command(command):
    assert "default sub-command" not in command("run", "--help").result.stdout

def test_help_shows_each_command(command, runs):
    result = command("--help")
    assert result.status == 0 and runs == []
    for name in ("run", "exit", "list", "read"):
        assert any(line.strip().startswith(name) for line in result.lines)

# Times -------------------------------------------------------------------- #

@pytest.mark.parametrize("text, expected", [
    ("15m", NOW - timedelta(minutes=15)), ("2h", NOW - timedelta(hours=2)),
    ("3d", NOW - timedelta(days=3)), ("1.5s", NOW - timedelta(seconds=1.5)),
    ("02:30", NOW.replace(hour=2, minute=30)),
    ("02:30:09", NOW.replace(hour=2, minute=30, second=9)),
    ("2026-12-28", NOW.replace(day=28, hour=0)),
    ("2026-12-28 09:00", NOW.replace(day=28, hour=9)),
    ("2026-12-28T09:00:00Z", NOW.replace(day=28, hour=9)),
    ("2026-12-28T09:00:00+11:00", NOW.replace(day=27, hour=22))])
def test_a_time_in_utc(text, expected):
    assert parse_time(text, utc=True, now=NOW)[0] == expected

def test_a_time_with_no_zone_is_local():
    at, age = parse_time("09:00", now=NOW)
    local = at.astimezone()
    assert (local.hour, local.minute, age) == (9, 0, None)
    assert local.date() == NOW.astimezone().date()
    assert parse_time("2026-12-28 09:00", now=NOW)[0].astimezone().hour == 9
    assert parse_time("15m", now=NOW)[1] == 900

@pytest.mark.parametrize("text",
    ["", "x", "15", "15w", "25:00", "2026-13-01", "-3d", "9" * 30 + "d"])
def test_a_time_that_is_not_correct(text):
    with pytest.raises(click.BadParameter):
        parse_time(text)

# With the store ----------------------------------------------------------- #

@pytest.fixture
def store(start, clock):
    """Records of three sources, one record each minute, from 03:00 UTC"""

    actor = start()
    for index in range(12):
        level = "ERROR" if index % 4 == 3 else "INFO"
        deliver(actor, A if index % 2 else B,
            f"{clock['time'].isoformat()} {level:>8} NAME text {index}")
        clock["add"](60)
    deliver(actor, "aikotest/other/1/0/log", "a traceback")
    deliver(actor, "aikotest/host/1/0/state", "(absent)")
    actor.close_store()
    return "file:store"

def numbers(result):
    assert result.status == 0, result.result.output
    return [line.rpartition(" ")[2] for line in result.lines]

@pytest.mark.parametrize("options, expected", [
    ([], "3 4 5 6 7 8 9 10 11 traceback --"),
    (["-n", 2], "11 traceback --"), (["--count", "all"],
        "0 1 2 3 4 5 6 7 8 9 10 11 traceback --"),
    ([A], "1 3 5 7 9 11 --"), ([A, "-n", 1], "11 --"),
    (["aikotest/+/1/0/log", "-n", 3], "9 11 traceback --"),
    (["--level", "error"], "3 7 11 traceback --"),
    (["-l", "ERROR", "-n", 2], "11 traceback --"),
    (["--grep", "text 1"], "1 10 11 --"),
    (["-g", "TEXT 1$"], "--"), (["-g", "TEXT 1$", "-i"], "1 --"),
    (["--since", "2026-12-29T03:09:00Z"], "9 10 11 traceback --"),
    (["--until", "2026-12-29T03:02:00Z"], "0 1 2"),
    (["--since", "03:02", "--until", "03:04", "--utc",
        "--since", "2026-12-29 03:02", "--until", "2026-12-29 03:04"],
        "2 3 4"),
    (["aikotest/absent/1/0/log"], ""), (["--kind", "history"], "")])
def test_read_with_each_option(command, store, options, expected):
    assert numbers(command("read", "-b", "--store", store, *options)) ==  \
        expected.split()

def test_read_a_large_store_in_parts(command, store, monkeypatch):
    monkeypatch.setattr(recorder_cli, "READ_SIZE", 2)
    result = command("read", "-b", "--store", store, "-n", 3, "-g", "text")
    assert numbers(result) == ["9", "10", "11", "--"]

def test_the_source_is_shown_if_there_can_be_several(command, store):
    result = command("read", "-b", "--store", store, "--utc", "-n", 1, A)
    assert result.lines == [
        "2026-12-29T03:11:00+00:00    ERROR NAME text 11",
        "2026-12-29T03:12:00.000000+00:00 -- process ended --"]
    result = command("read", "-b", "--store", store, "--number", "-n", 1)
    assert result.lines[0].startswith("12 aikotest/other/1/0/log ")

def test_read_in_json(command, store):
    result = command("read", "-b", "--store", store, "--json", "-n", 1, A)
    assert [json.loads(line) for line in result.lines] == [
        {"type": "record", "kind": "log", "source": A, "number": 11,
         "time": "2026-12-29T03:11:00.000000+00:00",
         "text": "2026-12-29T03:11:00+00:00    ERROR NAME text 11"},
        {"type": "ended", "kind": "log", "source": A, "number": 13,
         "time": "2026-12-29T03:12:00.000000+00:00"}]

def test_list_the_store(command, store):
    result = command("list", "-b", "--store", store, "--utc")
    assert [line.split() for line in result.lines] == [
        ["KIND", "COUNT", "FIRST", "LAST", "SOURCE"],
        ["log", "7", "2026-12-29T03:01:00.000000+00:00",
         "2026-12-29T03:12:00.000000+00:00", A],
        ["log", "6", "2026-12-29T03:00:00.000000+00:00",
         "2026-12-29T03:10:00.000000+00:00", B],
        ["log", "1", "2026-12-29T03:12:00.000000+00:00",
         "2026-12-29T03:12:00.000000+00:00", "aikotest/other/1/0/log"]]
    result = command("list", "-b", "--store", store, "--json", B)
    assert [json.loads(line)["source"] for line in result.lines] == [B]
    assert len(command("list", "-b", "--store", store, "-k",
        "history").lines) == 1

def test_follow_shows_absent_records_one_time(start):
    """The newest record is damaged, and only a mark follows it"""

    actor = start()
    deliver(actor, A, "one", "two")
    actor.close_store()
    with open("log/0", "r+b") as file:
        data = file.read()
        file.seek(data.index(b"two"))
        file.write(b"TWO")
    writer = start()
    reader = recorder_cli.StoreReader(
        writer._store, "log", ["*"], recorder_cli.RecordFilter())

    shown = list(reader.all())
    assert ["absent" in str(record) for record in shown] == [False, True]
    for _ in range(3):
        assert list(reader.later()) == []
    deliver(writer, A, "three")
    writer._write_timer()
    later = list(reader.later())
    assert len(later) == 1 and "three" in str(later[0])

def test_json_has_no_control_character(command, start, tmp_path):
    actor = start(tmp_path / "store")
    deliver(actor, A, "\x9b31m caf\u00e9")
    actor.close_store()
    line, = command("read", "-b", "--store", "file:store", "--json").lines
    assert line.isascii()
    assert json.loads(line)["text"] == "\x9b31m caf\u00e9"

def test_the_store_is_not_changed(command, store, tmp_path):
    def contents():
        return {path: (path.is_file() and path.read_bytes(),
                       path.lstat().st_mtime_ns)
                for path in sorted((tmp_path / "store").rglob("*"))}

    (tmp_path / "store/log/summary").unlink(missing_ok=True)
    before = contents()
    command("read", "-b", "--store", store, "-n", "all")
    command("list", "-b", "--store", store)
    assert contents() == before

def test_a_store_that_is_not_there(command, tmp_path):
    for name in ("read", "list"):
        result = command(name, "-b", "--store", "file:absent")
        assert result.status == 1 and "no store" in result.error
    assert os.listdir(tmp_path) == []

@pytest.mark.parametrize("arguments", [
    ["read", "--store", "file:x"], ["read", "-n", 0], ["read", "-n", "x"],
    ["read", "--grep", "("], ["read", "--level", "BAD"],
    ["read", "--since", "x"], ["read", "-f", "--until", "1h"],
    ["read", "-f", "-k", "history"], ["read", "a/#/b"], ["list", "a/#/b"],
    ["read", *["a/b"] * 65], ["read", "-k", "metrics"]])
def test_an_option_that_is_not_correct(command, arguments):
    result = command(*arguments)
    assert result.status == 2 and "Error" in result.error

# Through the Recorder ----------------------------------------------------- #

@pytest.fixture
def network(monkeypatch):
    """A Recorder that a client discovers.  "network.lose" has the numbers of
    the messages of each reply that are lost, and "live" the live messages
    that arrive before the reply"""

    class Network:
        actor, lose, live, found = None, (), (), True
        requests = []

        def discover(self, interface, service_filter, add_handler):
            assert service_filter.protocol.endswith("/recorder:1")
            if self.found:
                add_handler(("aikotest/host/9/1", "recorder"), self)

        def _call(self, name, *arguments):
            self.requests.append((name, *arguments[1:]))
            for topic, payload in self.live:
                self.deliver(topic, payload.encode())
            if name != "exit":
                self.index = 0
                _, arguments = parse(generate(name, arguments))
                getattr(self.actor, name)(*arguments)

        def __getattr__(self, name):
            if name not in ("exit", "list", "read"):
                raise AttributeError(name)
            return lambda *arguments: self._call(name, *arguments)

        def deliver(self, topic, payload):
            handlers = aiko.process._message_handlers
            for name in aiko.process.topic_matcher(topic, handlers):
                for handler in list(handlers[name]):
                    owner = getattr(handler, "__self__", None)
                    if not isinstance(owner, Recorder):  # only the command
                        handler(aiko.aiko, topic, payload)

        def publish(self, topic, payload):
            if topic == "aikotest/host/9/1/control":
                _, (reply, _, names) = parse(payload)
                for name in names:
                    self.deliver(reply, "(add {} {})".format(
                        name, self.actor.ec_producer.get(name)))
            elif "/response_" in topic:
                if self.index not in self.lose:
                    self.deliver(topic, payload)
                self.index += 1

        subscribe = unsubscribe = lambda self, topic: None

    network = Network()
    network.requests = []
    monkeypatch.setattr(recorder_cli, "do_discovery", network.discover)
    monkeypatch.setattr(aiko.aiko, "message", network)
    monkeypatch.setattr(aiko.process.connection, "is_connected",
        lambda state: state == aiko.ConnectionState.TRANSPORT)

    def run(loop_when_no_handlers=False):
        while not finished:
            timer = event.event_list.head
            while timer and "timeout" not in timer.handler.__name__ and  \
                "no_recorder" not in timer.handler.__name__:
                timer = timer.next
            if not timer:                            # "--follow"
                raise KeyboardInterrupt
            timer.handler()
        finished.clear()
    finished = []
    monkeypatch.setattr(aiko.process, "run", run)
    monkeypatch.setattr(
        aiko.process, "terminate", lambda status=0: finished.append(status))
    network.finished = finished
    yield network
    for topic, handlers in list(aiko.process._message_handlers.items()):
        if "/variables_" in topic or "+" in topic:
            for handler in list(handlers):
                aiko.process.remove_message_handler(handler, topic)

@pytest.fixture
def recorder(network, start, clock):
    network.actor = start()
    for index in range(200):
        deliver(network.actor, A if index % 2 else B, f"text {index}")
        clock["add"](1)
    return network

def test_read_through_the_recorder(command, recorder):
    result = command("read", "-n", 3)
    assert result.status == 0, result.result.output
    assert [line.split()[-1] for line in result.lines] == ["197", "198", "199"]
    assert recorder.requests == [("read", "log", ["*"], 3, "*")]
    assert result.error == ""

    assert numbers(command("read", "-n", 2, A)) == ["197", "199"]
    assert numbers(command("read", "-n", 2, "--grep", "text 1.$")) ==  \
        ["18", "19"]
    assert recorder.requests[-1] == ("read", "log", ["*"], "*", "*")
    assert numbers(command("read", "-n", "all", "--since", "10s")) ==  \
        [str(number) for number in range(190, 200)]
    assert recorder.requests[-1] == ("read", "log", ["*"], "*", 10.0)

def test_since_a_time_through_the_recorder(command, recorder, clock):
    """The clocks of two hosts can differ, so the request has a margin, and
    the command compares the arrival time"""

    result = command("read", "--since", "2026-12-29T03:03:15Z", "-n", "all")
    assert numbers(result) == ["195", "196", "197", "198", "199"]
    assert recorder.requests[-1][4] >= 60

def test_a_limited_reply_says_so(command, recorder):
    recorder.actor._ec_producer_change_handler("update", "reply_limit", "50")

    result = command("read", "-n", "all", "--grep", "text 1$")
    assert result.status == 0 and result.lines == []
    assert "50 records were examined" in result.error and "-b" in result.error
    assert "50 records" in command("read", "-n", 60).error
    assert command("read", "-n", 50).error == ""
    assert command("read", "-n", 2, "--grep", "text").error == ""

@pytest.mark.parametrize("lost, expected", [
    (0, 200), (1, 136), (2, 136), (4, 192)])        # 64, 64, 64 and 8 records
def test_a_timeout_shows_the_part_that_arrived(
    command, recorder, lost, expected):
    """The first, a middle and the last message are lost"""

    recorder.lose = [lost]
    result = command("read", "-n", "all", "-t", 2)
    assert result.status == 1
    assert len(result.lines) == expected
    assert "not complete" in result.error and str(expected) in result.error

    result = command("list")
    if lost < 2:
        assert result.status == 1 and result.lines == []
        assert "not complete" in result.error

def test_list_through_the_recorder(command, recorder):
    result = command("list")
    assert result.status == 0, result.result.output
    assert [line.split()[-1] for line in result.lines] == ["SOURCE", A, B]
    assert [request[:2] for request in recorder.requests] ==  \
        [("list", "log"), ("list", "history")]
    assert [json.loads(line)["count"] for line in
        command("list", "--json", "-k", "log", A).lines] == [100]

@pytest.mark.parametrize("arguments", [["read"], ["list"], ["exit"],
    ["read", "-f"]])
def test_no_recorder(command, network, arguments):
    network.found = False
    result = command(*arguments, "-t", 2)
    assert result.status == 1 and result.lines == []
    assert "no Recorder answered in 2 seconds" in result.error
    assert "--bootstrap" in result.error

def test_a_recorder_that_does_not_answer(command, recorder):
    recorder.lose = range(9)
    result = command("read", "-n", 5)
    assert result.status == 1 and "not complete" in result.error

@pytest.mark.parametrize("name", ["read", "list"])
def test_a_recorder_that_does_not_store(
    command, network, start, monkeypatch, name):

    """Its reply is empty, and that is not "no records" """

    network.actor = start(store=False)
    monkeypatch.setattr(network.actor.logger, "warning", lambda text: None)
    result = command(name)
    assert result.status == 1 and result.lines == []
    assert '"storage.state" is "none"' in result.error

def test_exit(command, recorder):
    result = command("exit")
    assert result.status == 0, result.result.output
    assert recorder.requests == [("exit", )]

def test_no_command_uses_the_store_without_b(command, recorder, monkeypatch):
    """The Recorder has its store open, and a client opens none"""

    def refuse(*arguments, **keywords):
        raise AssertionError("The command opened the store")
    for name in ("RecordStoreFileImpl", "open_store", "open_store_to_read",
                 "store_directory"):
        monkeypatch.setattr(recorder_cli, name, refuse)
    monkeypatch.setattr(record_store_module, "lock_store", refuse)

    for arguments in (["read"], ["list"], ["exit"],
                      ["read", "--since", "1h", "-n", "all"]):
        assert command(*arguments).status == 0
        recorder.found = False
        assert command(*arguments).status == 1
        recorder.found = True
    assert isinstance(command("read", "-b").result.exception, AssertionError)

def test_follow_through_the_recorder(command, recorder, monkeypatch):
    """A live record that is also in the reply is shown one time.  With no
    SOURCE, the command follows its own namespace, so that must be the one
    of the test topics"""

    monkeypatch.setattr(
        recorder_cli, "get_namespace", lambda: A.split("/")[0])
    recorder.live = [(A, "text 199"), (B, "new 1"), (A, "new 2")]
    result = command("read", "-f", "--utc", "-n", 4)
    assert result.status == 0, result.result.output
    assert [line.split(" ", 2)[2] for line in result.lines] ==  \
        ["text 198", "text 199", "new 1", "new 2"]

# Aiko Services tests: "aiko_recorder doctor"
# ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
# One test, or more, for each area that it examines (Recorder plan, section
# 4.16).  The store is real, and the Recorder that a client discovers is a
# double.  test_recorder_mqtt.py runs the complete command.
#
# Usage
# ~~~~~
# pytest src/aiko_services/tests/unit/test_recorder_doctor.py

import json
import os
import shutil

import pytest

from aiko_services.main import record_store as record_store_module
from aiko_services.main import recorder_cli
from aiko_services.main.recorder import PROTOCOL
from aiko_services.main.utilities import get_hostname
from aiko_services.tests.unit.test_recorder_cli import command
from aiko_services.tests.unit.test_recorder_requests import clock
from aiko_services.tests.unit.test_recorder_restore import (
    A, deliver, disk, host, start
)

RECORDER = f"aikotest/{get_hostname()}/9/1"

@pytest.fixture
def doctor(command, tmp_path, monkeypatch):
    """doctor(*arguments) gives (status, {area: [(result, text)]}).  The
    Recorder operates, unless "found" or "variables" is changed"""

    def run(*arguments):
        monkeypatch.setattr(recorder_cli, "find_recorders",
            lambda timeout: (run.found, run.variables, run.end))
        result = command("doctor", "--json", "--store", "file:store",
            *arguments)
        assert result.lines, result.result.output
        report = json.loads(result.lines[0])
        assert ["OK", "WARNING", "FAULT"].index(report["result"]) ==  \
            result.status
        areas = {}
        for check in report["checks"]:
            areas.setdefault(check["area"], []).append(
                (check["result"], check["text"]))
            assert check["result"] != "FAULT" or check["advice"] or  \
                "ln -sfn" in check["text"] or "no store" in check["text"]
        return result.status, areas
    run.found = {RECORDER: PROTOCOL}
    run.variables = {"storage.state": "storing", "metrics.not_stored": "0",
        "storage.url": f"file:{tmp_path}/store/", "storage_free": "10"}
    run.end = "finished"
    return run

@pytest.fixture
def store(start, clock):
    """The Recorder has 40 records in several files, and operates"""

    monkeypatch_size = record_store_module.record_store_args.__defaults__
    record_store_module.record_store_args.__defaults__ = (1000, False)
    try:
        actor = start()
    finally:
        record_store_module.record_store_args.__defaults__ = monkeypatch_size
    for index in range(40):
        deliver(actor, A, f"text {index}")
        clock["add"](1)
    actor._write_timer()
    return actor

def problems(areas):
    return {area for area, checks in areas.items()
            if any(result != "OK" for result, _ in checks)}

def text_of(areas, area):
    return " ".join(text for result, text in areas[area] if result != "OK")

def test_a_correct_store(doctor, store):
    status, areas = doctor()
    assert status == 0, areas
    assert list(areas) ==  \
        ["Location", "Records", "Files", "Index", "Stops", "Recorder"]
    assert "log: 40 lines" in areas["Records"][0][1]
    assert doctor("--quick")[0] == 0

# Location ----------------------------------------------------------------- #

def test_no_store(doctor, tmp_path):
    status, areas = doctor()
    assert status == 2 and "no store" in text_of(areas, "Location")
    assert os.listdir(tmp_path) == []

def test_a_copied_store(doctor, store, tmp_path):
    store.close_store()
    os.rename(tmp_path / "store", tmp_path / "other")
    shutil.copytree(tmp_path / "other", tmp_path / "store", symlinks=True)
    (tmp_path / "store/.root").unlink()
    (tmp_path / "store/.root").symlink_to(tmp_path / "other")
    status, areas = doctor()
    assert status == 2 and "ln -sfn" in text_of(areas, "Location")

def test_the_permissions(doctor, store, tmp_path):
    (tmp_path / "store").chmod(0o755)
    status, areas = doctor()
    assert status == 1 and "755" in text_of(areas, "Location")

def test_the_owner(doctor, store, monkeypatch):
    monkeypatch.setattr(os, "geteuid", lambda: 12345)
    status, areas = doctor()
    assert status == 1 and "different user" in text_of(areas, "Location")

def test_the_free_space(doctor, store, disk):
    disk["free"] = 20
    assert doctor()[0] == 0
    doctor.variables["storage_free"] = "30"          # the value in force
    status, areas = doctor()
    assert status == 2 and "limit is 30%" in text_of(areas, "Location")

def test_a_later_version(doctor, store, tmp_path):
    store.close_store()
    (tmp_path / "store/lock").write_bytes(
        record_store_module._close_line("(store 2"))
    status, areas = doctor()
    assert status == 2 and "version 2" in text_of(areas, "Location")

# Records, files and index ------------------------------------------------- #

def test_a_lost_record(doctor, store, tmp_path):
    path = tmp_path / "store/log/1"
    data = path.read_bytes()
    path.write_bytes(data.replace(b"6:text ", b"6:TEXT ", 1)
        if b"6:text " in data else data.replace(b"7:text ", b"7:TEXT ", 1))
    status, areas = doctor()
    assert status == 2 and "Records" in problems(areas)
    assert "1 records are lost" in text_of(areas, "Records")
    assert "1 lines are damaged" in text_of(areas, "Records")

def test_a_write_that_is_not_complete(doctor, store, tmp_path):
    """It is usual while the Recorder operates, and not after a stop"""

    name = max((path for path in (tmp_path / "store/log").iterdir()
                if path.name.isdigit()), key=lambda path: int(path.name))
    with open(name, "ab") as file:
        file.write(b"(record 40 2026-")
    assert doctor()[0] == 0

    os.close(store._store_lock)                      # an abrupt stop
    store._store = store._store_lock = None
    status, areas = doctor()
    assert status == 1 and problems(areas) >= {"Records"}

def test_a_file_that_is_absent(doctor, store, tmp_path):
    (tmp_path / "store/log/1").unlink()
    status, areas = doctor()
    assert status == 2 and "log/1: absent" in text_of(areas, "Files")
    assert "are lost" in text_of(areas, "Records")

def test_an_index_that_is_not_correct(doctor, store, tmp_path):
    path = tmp_path / "store/log/0.index"
    path.write_bytes(path.read_bytes()[:-9])
    status, areas = doctor()
    assert status == 1 and problems(areas) == {"Index"}
    assert "0.index" in text_of(areas, "Index")

def test_a_summary_that_is_absent(doctor, store, tmp_path):
    (tmp_path / "store/log/summary").unlink()
    status, areas = doctor()
    assert status == 1 and problems(areas) == {"Index"}

def test_a_file_that_closes_at_that_moment(doctor, store, monkeypatch):
    """The first examination can see a file before its index"""

    check = record_store_module._Sequence.check
    calls = []
    def check_first(self, quick):
        calls.append(self._kind)
        report = check(self, quick)
        if calls.count(self._kind) == 1:
            report["problems"].append(("0.index", "absent, or not correct"))
        return report
    monkeypatch.setattr(record_store_module._Sequence, "check", check_first)
    assert doctor()[0] == 0

# Stops -------------------------------------------------------------------- #

def test_an_abrupt_stop(doctor, store, start):
    os.close(store._store_lock)
    store._store = store._store_lock = None
    start()
    status, areas = doctor()
    assert status == 1 and problems(areas) == {"Stops"}
    assert "abrupt stops: 1 (2026-12-29T03:00:40" in text_of(areas, "Stops")

def test_a_clock_that_goes_back(doctor, store, clock):
    clock["add"](-3600)
    deliver(store, A, "text")
    store._write_timer()
    status, areas = doctor()
    assert status == 1 and problems(areas) == {"Stops"}
    assert "the clock went back: 1" in text_of(areas, "Stops")

# Recorder ----------------------------------------------------------------- #

def test_no_recorder(doctor, store):
    doctor.found, doctor.variables = {}, {}
    status, areas = doctor()
    assert status == 1 and problems(areas) == {"Recorder"}
    assert "A process has the lock" in text_of(areas, "Recorder")
    doctor.end = "no server"
    assert "no connection to the MQTT" in text_of(doctor()[1], "Recorder")
    store.close_store()
    assert "No process has the lock" in text_of(doctor()[1], "Recorder")

@pytest.mark.parametrize("change, status, text", [
    ({"storage.state": "fault"}, 2, "fault"),
    ({"storage.state": "stopped"}, 2, "stopped"),
    ({"storage.state": "none"}, 1, "none"),
    ({"storage.state": "restoring"}, 0, ""),
    ({"metrics.not_stored": "7"}, 1, "7 records were not stored"),
    ({"storage.url": "file:/x/"}, 1, "different store: file:/x/")])
def test_the_state_of_the_recorder(doctor, store, change, status, text):
    doctor.variables.update(change)
    result, areas = doctor()
    assert result == status, areas
    assert text in text_of(areas, "Recorder")

@pytest.mark.parametrize("found, text", [
    ({RECORDER: PROTOCOL, "aikotest/other/1/1": PROTOCOL}, "2 Recorders"),
    ({RECORDER: PROTOCOL, "aikotest/other/1/1":
        PROTOCOL.replace(":1", ":0")}, "version 0, and not 1"),
    ({"aikotest/other/1/1": PROTOCOL}, "on other")])
def test_other_recorders(doctor, store, found, text):
    doctor.found = found
    status, areas = doctor()
    assert status == 1 and text in text_of(areas, "Recorder")

# The command -------------------------------------------------------------- #

def test_the_exit_status(doctor, store, tmp_path):
    """The most serious result"""

    assert doctor()[0] == 0
    (tmp_path / "store").chmod(0o755)
    assert doctor()[0] == 1
    doctor.variables["storage.state"] = "fault"
    assert doctor()[0] == 2

def test_doctor_changes_nothing(doctor, store, tmp_path):
    def contents():
        return {path: (path.is_file() and path.read_bytes(),
                       path.lstat().st_mtime_ns, path.lstat().st_mode)
                for path in sorted((tmp_path / "store").rglob("*"))}

    (tmp_path / "store/log/0.index").unlink()
    (tmp_path / "store/log/summary").unlink()
    before = contents()
    for arguments in ([], ["--quick"]):
        assert doctor(*arguments)[0] == 1
        assert contents() == before

def test_the_text(command, doctor, store, tmp_path):
    (tmp_path / "store").chmod(0o755)
    doctor()                                         # it sets the double
    result = command("doctor", "--store", "file:store")
    assert result.status == 1
    assert result.lines[0].startswith("OK       Location  The store is /")
    assert any(line.startswith("WARNING  Location  ") for line in result.lines)
    assert any(line.strip().startswith("Advice: chmod 700")
               for line in result.lines)

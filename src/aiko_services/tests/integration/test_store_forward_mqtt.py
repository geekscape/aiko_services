# Usage
# ~~~~~
# pytest [-s] integration/test_store_forward_mqtt.py
#
# Integration tests of the sending end of a StoreForward link over MQTT
# (MVP plan Y3.1): StoreForwardSender with StoreForwardMessageMQTTClient, a
# real "mosquitto" MQTT server on a free local port, and a receiver that
# answers each segment.  The sending end connects through the network chaos
# monkey (tests/chaos/network_chaos_monkey.py).  Skipped when "mosquitto"
# isn't installed
#
# To Do
# ~~~~~
# - Use the receiving end of MVP plan Y4.1 in place of Receiver

import os

import pytest

pytest.importorskip("paho.mqtt.client")

from aiko_services.main.store_forward.link_connection_mqtt import (
    LinkConnectionMQTT
)
from aiko_services.main.store_forward.store_forward_mqtt import (
    DEFAULT_MAX_PAYLOAD, StoreForwardMessageMQTTClient
)
from aiko_services.tests.integration.test_link_connection_mqtt import (
    MOSQUITTO, _free_port, _start_chaos_monkey, _start_mosquitto, _stop
)
from aiko_services.tests.store_forward_link_helpers import (
    Receiver, SenderHarness, write_file
)

pytestmark = pytest.mark.skipif(not MOSQUITTO, reason="mosquitto not installed")

LINK_ID = "edge01"
_MAX_PACKET = 16 * 1024 * 1024   # mosquitto "max_packet_size" for the test
_QUERY = "keepalive=2&connect_timeout=2"
_LINK_OPTIONS = {"backoff_minimum": 0.1, "backoff_maximum": 0.5}

@pytest.fixture
def link(tmp_path):
    port = _free_port()
    proxy_port = _free_port()
    extra = f"max_packet_size {_MAX_PACKET}\n"
    processes = {"mosquitto": _start_mosquitto(tmp_path, port, extra=extra)}
    processes["proxy"] = _start_chaos_monkey("proxy", proxy_port, port)
    outbox = tmp_path / "out"
    outbox.mkdir()
    message = StoreForwardMessageMQTTClient(
        f"mqtt://127.0.0.1:{proxy_port}/?{_QUERY}", LINK_ID,
        max_payload=_MAX_PACKET - 1024, link_options=_LINK_OPTIONS)
    harness = SenderHarness(outbox, message, grace_time=3.0)
    receiver = Receiver(LinkConnectionMQTT,
        f"mqtt://127.0.0.1:{port}/?{_QUERY}", LINK_ID, **_LINK_OPTIONS)
    state = {"harness": harness, "receiver": receiver, "port": port,
             "proxy_port": proxy_port, "processes": processes,
             "tmp_path": tmp_path}
    assert harness.run_until(message.link.is_connected)
    assert harness.run_until(receiver.link.is_connected)
    yield state
    harness.stop()
    receiver.stop()
    for process in processes.values():
        _stop(process)

def test_files_go_in_order_over_mqtt(link):
    harness, receiver = link["harness"], link["receiver"]
    for name in ["b.csv", "a.csv", "c.csv"]:
        write_file(harness.outbox, name, name * 1000)
    assert harness.run_until(lambda: len(harness.sent()) == 3)
    assert receiver.names() == ["a.csv", "b.csv", "c.csv"]
    assert harness.waiting() == []

def test_a_large_file_over_mqtt(link):
    """mosquitto 2.1 closes a connection that sends a packet larger than
    "max_packet_size", default 2,000,000 bytes.  This server allows 16 MiB"""

    harness, receiver = link["harness"], link["receiver"]
    data = "x" * (4 * 1024 * 1024 + 7)        # a 4.3 MB test file (DY2)
    write_file(harness.outbox, "large.csv", data)
    assert harness.run_until(lambda: harness.sent() == ["large.csv"])
    assert receiver.received == [("large.csv", data.encode())]

def test_a_file_above_max_payload_is_rejected(link):
    harness, receiver = link["harness"], link["receiver"]
    harness.message.max_payload = DEFAULT_MAX_PAYLOAD
    write_file(harness.outbox, "large.csv", "x" * DEFAULT_MAX_PAYLOAD)
    write_file(harness.outbox, "small.csv", "x")
    assert harness.run_until(lambda: harness.sent() == ["small.csv"])
    assert receiver.names() == ["small.csv"]   # large.csv was not sent
    assert os.listdir(os.path.join(harness.outbox, ".rejected")) ==  \
        ["large.csv"]
    assert harness.message.link.metrics["disconnects"] == 0

def test_a_10_mb_file_over_mqtt(link):
    """10 MB as one segment: mosquitto "max_packet_size" 16 MiB here"""

    harness, receiver = link["harness"], link["receiver"]
    data = os.urandom(10 * 1000 * 1000)
    with open(os.path.join(harness.outbox, "large.csv"), "wb") as file:
        file.write(data)
    assert harness.run_until(lambda: harness.sent() == ["large.csv"],
                             timeout=30.0)
    assert receiver.received == [("large.csv", data)]

def test_link_fault_then_files_go(link):
    harness, receiver = link["harness"], link["receiver"]
    _stop(link["processes"].pop("proxy"))     # hardfail
    write_file(harness.outbox, "a.csv", "a")
    assert harness.run_until(lambda: "a.csv" in harness.sender.retry_after)
    link["processes"]["proxy"] = _start_chaos_monkey(
        "proxy", link["proxy_port"], link["port"])
    write_file(harness.outbox, "b.csv", "b")
    assert harness.run_until(lambda: harness.sent() == ["a.csv", "b.csv"],
                             timeout=20.0, end_backoff=True)
    assert receiver.names() == ["a.csv", "b.csv"]

def test_server_restart_during_sends(link):
    harness, receiver = link["harness"], link["receiver"]
    receiver.answer = lambda fields, data: None    # no answer yet
    write_file(harness.outbox, "a.csv", "a")
    assert harness.run_until(lambda: receiver.names() == ["a.csv"])
    _stop(link["processes"].pop("mosquitto"))
    link["processes"]["mosquitto"] = _start_mosquitto(
        link["tmp_path"], link["port"],
        extra=f"max_packet_size {_MAX_PACKET}\n")
    receiver.answer = lambda fields, data: ("okay", None)
    assert harness.run_until(lambda: harness.sent() == ["a.csv"],
                             timeout=20.0, end_backoff=True)
    assert receiver.names().count("a.csv") >= 2    # sent again

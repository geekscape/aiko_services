# Usage
# ~~~~~
# pytest [-s] integration/test_store_forward_mqtt_link.py
#
# Integration tests of the two ends of a StoreForward link over MQTT with
# "store_state: producer" (MVP plan Y3 and Y4): the sending end
# (StoreForwardSender, StoreForwardMessageMQTTClient) connects through the
# network chaos monkey to a real "mosquitto", and the receiving end
# (StoreForwardLinkReceiver, LinkSegmentReader) connects to it directly.
# The segments are real TextCodec segments.  Skipped when "mosquitto"
# isn't installed
#
# To Do
# ~~~~~
# - None, yet !

import os

import pytest

pytest.importorskip("paho.mqtt.client")

from aiko_services.elements.media.store_forward_base import SegmentWriter
from aiko_services.elements.media.store_forward_io import TextCodec
from aiko_services.main.store_forward.store_forward_mqtt import (
    StoreForwardMessageMQTTClient
)
from aiko_services.tests.integration.test_link_connection_mqtt import (
    MOSQUITTO, _free_port, _start_chaos_monkey, _start_mosquitto, _stop
)
from aiko_services.tests.store_forward_link_helpers import (
    Cloud, SenderHarness, run_until
)

pytestmark = pytest.mark.skipif(not MOSQUITTO, reason="mosquitto not installed")

LINK_ID = "farm0"
_QUERY = "keepalive=2&connect_timeout=2"
_LINK_OPTIONS = {"backoff_minimum": 0.1, "backoff_maximum": 0.5}
_MAX_PACKET = 16 * 1024 * 1024

@pytest.fixture
def link(tmp_path, monkeypatch):
    monkeypatch.setenv("AIKO_NAMESPACE", "aikotest")
    port, proxy_port = _free_port(), _free_port()
    extra = f"max_packet_size {_MAX_PACKET}\n"
    processes = {"mosquitto": _start_mosquitto(tmp_path, port, extra=extra),
                 "proxy": _start_chaos_monkey("proxy", proxy_port, port)}
    outbox = tmp_path / "out"
    outbox.mkdir()
    message = StoreForwardMessageMQTTClient(
        f"mqtt://127.0.0.1:{proxy_port}/?{_QUERY}", LINK_ID,
        max_payload=_MAX_PACKET - 65536, link_options=_LINK_OPTIONS)
    farm = SenderHarness(outbox, message, grace_time=4.0)
    cloud = Cloud(f"mqtt://127.0.0.1:{port}/?{_QUERY}", LINK_ID,
                  commit_timeout=1.0, **_LINK_OPTIONS)
    writer = SegmentWriter(str(outbox), "farm0", TextCodec(compress="gzip"),
                           str(tmp_path))
    state = {"farm": farm, "cloud": cloud, "writer": writer, "port": port,
             "proxy_port": proxy_port, "processes": processes,
             "tmp_path": tmp_path, "extra": extra}
    assert run_until(farm, cloud, lambda: message.link.is_connected()
                     and cloud.receiver.is_connected())
    yield state
    farm.stop()
    cloud.stop()
    for process in processes.values():
        _stop(process)

def _write(state, texts):
    return [state["writer"].write({"text": text})[0] for text in texts]

def test_segments_in_order_over_mqtt(link):
    farm, cloud = link["farm"], link["cloud"]
    texts = [f"row,{i}\n" * 100 for i in range(5)]
    names = _write(link, texts)
    assert run_until(farm, cloud, lambda: len(farm.sent()) == 5)
    assert cloud.applied == list(zip(names, texts))

def test_a_10_mb_csv_segment_over_mqtt(link):
    """One CSV text of 10 MB, gzip, as one segment and one apply"""

    farm, cloud = link["farm"], link["cloud"]
    text = "".join(f"2026-12-18T00:00:{i % 60:02d}Z,{i},{os.urandom(8).hex()}\n"
                   for i in range(250000))
    assert len(text) > 10_000_000
    names = _write(link, [text])
    assert run_until(farm, cloud, lambda: farm.sent() == names, timeout=60.0)
    assert cloud.applied == [(names[0], text)]

def test_link_fault_then_segments_go(link):
    farm, cloud = link["farm"], link["cloud"]
    _stop(link["processes"].pop("proxy"))             # hardfail
    names = _write(link, ["a\n", "b\n"])
    assert run_until(farm, cloud,
        lambda: names[0] in farm.sender.retry_after)
    link["processes"]["proxy"] = _start_chaos_monkey(
        "proxy", link["proxy_port"], link["port"])
    assert run_until(farm, cloud, lambda: farm.sent() == names,
                     timeout=20.0, end_backoff=True)
    assert [name for name, _ in cloud.applied] == names

def test_server_restart_while_in_flight(link):
    """The answer is lost with the server: "failed_timeout", then the
    segment is sent again and applied again (idempotent apply)"""

    farm, cloud = link["farm"], link["cloud"]
    cloud.database = lambda frame: False              # hold it in flight
    names = _write(link, ["a\n"])
    assert run_until(farm, cloud, lambda: cloud.reader.in_flight is not None)
    _stop(link["processes"].pop("mosquitto"))
    link["processes"]["mosquitto"] = _start_mosquitto(
        link["tmp_path"], link["port"], extra=link["extra"])
    cloud.database = lambda frame: True
    assert run_until(farm, cloud, lambda: farm.sent() == names,
                     timeout=30.0, end_backoff=True)
    assert [name for name, _ in cloud.applied] == names

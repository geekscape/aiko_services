# Aiko Services Registrar: the primary election against a real MQTT server
#
# A stale retained "(primary found ...)" (a Registrar and its MQTT server
# stopped together, so the will was never sent) must not block a new
# Registrar: it probes the announced primary, publishes "(primary absent)"
# and becomes the primary.  A second Registrar against a live primary
# probes it and stays secondary.
#
# Each test has a private MQTT server ("mqtt_server.py"), and skips if the
# "mosquitto" executable is not installed.
#
#   pytest [-s] integration/test_registrar_election.py

import time

import pytest

pytest.importorskip("paho.mqtt.client")

from aiko_services.tests.integration.mqtt_server import (
    MqttServer, REGISTRAR, requires_mosquitto, wait_for)

ELECTION_TIMEOUT = 8.0        # seconds: probe 3 to 3.5, then the echo

pytestmark = requires_mosquitto

class Observer:
    """Records what arrives on the topics of the election"""

    def __init__(self, server):
        self.server = server
        self.boot_topic = f"{server.namespace}/service/registrar"
        self.collector = server.collect(
            self.boot_topic, f"{server.namespace}/+/+/+/probe")

    @property
    def messages(self):
        return list(self.collector.messages)

    def boot_payloads(self):
        return [payload for payload in self.collector.payloads(self.boot_topic)
                if payload]

    def wait_for(self, predicate, timeout):
        return wait_for(predicate, timeout)

    def publish_retained(self, payload):
        self.server.publish(self.boot_topic, payload, retain=True)

@pytest.fixture
def server():
    with MqttServer() as server:
        yield server

@pytest.fixture
def namespace(server):
    return server.namespace

@pytest.fixture
def observer(server):
    return Observer(server)

@pytest.fixture
def registrars(server):
    """Start Registrar processes; the server stops them afterwards"""

    return lambda: server.start(*REGISTRAR)

def test_stale_announcement_is_replaced(namespace, observer, registrars):
    stale = f"(primary found {namespace}/deadhost/4242/1 2 0)"
    observer.publish_retained(stale)
    assert observer.wait_for(lambda: stale in observer.boot_payloads(), 5)

    started_at = time.monotonic()
    registrars()
    prefix = f"(primary found {namespace}/"
    assert observer.wait_for(lambda: any(payload.startswith(prefix) and payload != stale
        for payload in observer.boot_payloads()), ELECTION_TIMEOUT), observer.messages
    elapsed = time.monotonic() - started_at
    payloads = observer.boot_payloads()
    absent = payloads.index("(primary absent)")
    new = next(index for index, payload in enumerate(payloads)
               if payload.startswith(prefix) and payload != stale)
    assert payloads[0] == stale and absent < new
    print(f"stale announcement replaced in {elapsed:.1f} s")

def test_second_registrar_stays_secondary(namespace, observer, registrars):
    registrars()
    prefix = f"(primary found {namespace}/"
    assert observer.wait_for(lambda: any(payload.startswith(prefix)
        for payload in observer.boot_payloads()), ELECTION_TIMEOUT), observer.messages
    primary = next(payload for payload in observer.boot_payloads()
                   if payload.startswith(prefix))
    before = len(observer.boot_payloads())

    registrars()
    replied = lambda: any(topic.endswith("/probe") and payload == "(item_count 0)"
                          for topic, payload, _ in observer.messages)
    assert observer.wait_for(replied, ELECTION_TIMEOUT), observer.messages
    time.sleep(1.0)                               # nothing more on the boot topic
    assert observer.boot_payloads()[before:] == []
    assert observer.boot_payloads()[-1] == primary

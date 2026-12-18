# Aiko Services: StoreForward null link, in process, with no network
# ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
# LinkConnectionNull has the interface of LinkConnectionMQTT
# (link_connection_mqtt.py), and a NullHub takes the place of the MQTT
# server.  The StoreForward MQTT transport over this link is the null
# transport (DY9): the same messages, events and states, for unit tests
# and for development with no MQTT server ...
#
#   hub = NullHub.get("null_hub_name")   # one hub for each name, in process
#   link = LinkConnectionNull("null://null_hub_name", "edge01",
#       topics=[answer_topic], on_message=handler, on_published=handler)
#
# The hub delivers each message on its own thread, in publish order, as an
# MQTT server does for one client and one topic.  A topic filter is an
# exact topic: the transport needs no wildcards.  Test controls ...
#
#   hub.set_up(False)       each link becomes not connected, as when the
#                           MQTT server stops.  True connects them again
#   hub.drop_next(topic)    the next message to the topic is lost, but the
#                           publish is confirmed
#   hub.hold(True)          messages wait in the hub, and no publish is
#                           confirmed, until hold(False)
#
# To Do
# ~~~~~
# - None, yet !

import collections
import logging
import threading
from typing import Any, Callable, List
from urllib.parse import urlsplit

from aiko_services.main.connection import Connection, ConnectionState

__all__ = ["LinkConnectionNull", "NullHub", "parse_null_url"]

DEFAULT_HUB = "default"
DEFAULT_QUEUE_SIZE = 16
_LOGGER = logging.getLogger(__name__)

def parse_null_url(link_url) -> str:
    """"null://HUB_NAME" or "null://" -> the hub name"""

    if not isinstance(link_url, str):
        raise ValueError(f"link_url must be a string: {link_url!r}")
    parts = urlsplit(link_url)
    if parts.scheme != "null":
        raise ValueError(f'link_url scheme must be "null": {link_url}')
    return parts.netloc or DEFAULT_HUB

# --------------------------------------------------------------------------- #

class NullHub:
    _hubs = {}
    _hubs_lock = threading.Lock()

    @classmethod
    def get(cls, name=DEFAULT_HUB):
        with cls._hubs_lock:
            if name not in cls._hubs:
                cls._hubs[name] = NullHub(name)
            return cls._hubs[name]

    @classmethod
    def remove(cls, name):
        with cls._hubs_lock:
            hub = cls._hubs.pop(name, None)
        if hub:
            hub.close()

    def __init__(self, name):
        self.name = name
        self.up = True
        self._held = False
        self._drop = collections.Counter()   # topic -> messages to lose
        self._links = []
        self._queue = collections.deque()    # (link, topic, payload, token)
        self._condition = threading.Condition()
        self._closed = False
        self.delivered = []                  # (topic, payload) for tests
        self._thread = threading.Thread(target=self._run, daemon=True,
            name=f"aiko_null_hub_{name}")
        self._thread.start()

    def close(self):
        with self._condition:
            self._closed = True
            self._condition.notify_all()

    def set_up(self, up):
        with self._condition:
            self.up = bool(up)
            links = list(self._links)
        for link in links:
            link._hub_state(self.up)

    def drop_next(self, topic, count=1):
        with self._condition:
            self._drop[topic] += count

    def hold(self, held):
        with self._condition:
            self._held = bool(held)
            self._condition.notify_all()

    def attach(self, link):
        with self._condition:
            self._links.append(link)
            up = self.up
        link._hub_state(up)

    def detach(self, link):
        with self._condition:
            if link in self._links:
                self._links.remove(link)
            lost = [item for item in self._queue if item[0] is link]
            self._queue = collections.deque(
                item for item in self._queue if item[0] is not link)
        for _, _, _, token in lost:
            link._published(token, False)

    def publish(self, link, topic, payload, token):
        with self._condition:
            if not self.up or self._closed:
                return False
            self._queue.append((link, topic, payload, token))
            self._condition.notify_all()
            return True

    def _run(self):
        while True:
            with self._condition:
                while not self._closed and (self._held or not self._queue):
                    self._condition.wait()
                if self._closed:
                    return
                link, topic, payload, token = self._queue.popleft()
                dropped = self._drop[topic] > 0
                if dropped:
                    self._drop[topic] -= 1
                subscribers = [subscriber for subscriber in self._links
                               if topic in subscriber.topics]
            if not dropped:
                self.delivered.append((topic, payload))
                for subscriber in subscribers:
                    subscriber._deliver(topic, payload)
            link._published(token, True)

    def lose_queued(self):
        """The MQTT server stopped: messages not yet delivered are lost,
        and their publish is not confirmed"""

        with self._condition:
            lost = list(self._queue)
            self._queue.clear()
        for link, _, _, token in lost:
            link._published(token, False)

# --------------------------------------------------------------------------- #

class LinkConnectionNull:
    def __init__(self,
        link_url: str,
        link_id: str,
        topics: List[str] = None,
        on_message: Callable[[str, bytes], None] = None,
        on_published: Callable[[Any, bool], None] = None,
        queue_size: int = DEFAULT_QUEUE_SIZE,
        logger: logging.Logger = None,
        **unused):

        self.hub_name = parse_null_url(link_url)
        self.link_url = link_url
        self.link_id = str(link_id)
        self.topics = list(topics or [])
        self.on_message = on_message
        self.on_published = on_published
        self.queue_size = int(queue_size)
        self.logger = logger if logger else _LOGGER
        self.info = f"link {self.link_id} null://{self.hub_name}"
        self.connection = Connection(f"link.{self.link_id}")
        self.reason = "disconnected"
        self.metrics = {"connects": 0, "disconnects": 0, "refusals": 0,
                        "published": 0, "refused": 0, "unconfirmed": 0}
        self._lock = threading.Lock()
        self._outstanding = 0
        self._hub = None

    def start(self):
        if self._hub is None:
            self._hub = NullHub.get(self.hub_name)
            self._hub.attach(self)

    def stop(self, timeout=None):
        hub, self._hub = self._hub, None
        if hub:
            hub.detach(self)
        self._set_state(ConnectionState.NONE, "stopped")

    def is_connected(self) -> bool:
        return self.connection.get_state() == ConnectionState.TRANSPORT

    def publish(self, topic, payload, token=None) -> bool:
        with self._lock:
            if self._hub is None or not self.is_connected()  \
                    or self._outstanding >= self.queue_size:
                self.metrics["refused"] += 1
                return False
            self._outstanding += 1
        if not self._hub.publish(self, topic, payload, token):
            with self._lock:
                self._outstanding -= 1
                self.metrics["refused"] += 1
            return False
        return True

    def status(self) -> dict:
        state = "connected" if self.is_connected() else "not_connected"
        return {"state": state, "reason": self.reason, **self.metrics}

    # Hub callbacks: hub thread, or the thread that changes the hub -------- #

    def _hub_state(self, up):
        if up:
            self.metrics["connects"] += 1
            self._set_state(ConnectionState.TRANSPORT, None)
        else:
            if self.is_connected():
                self.metrics["disconnects"] += 1
            self._set_state(ConnectionState.NONE, "disconnected")
            if self._hub:
                self._hub.lose_queued()

    def _deliver(self, topic, payload):
        if self.on_message:
            try:
                self.on_message(topic, payload)
            except Exception as error:
                self.logger.error(f"{self.info}: on_message(): {error}")

    def _published(self, token, published):
        with self._lock:
            self._outstanding = max(0, self._outstanding - 1)
        self.metrics["published" if published else "unconfirmed"] += 1
        if self.on_published:
            try:
                self.on_published(token, published)
            except Exception as error:
                self.logger.error(f"{self.info}: on_published(): {error}")

    def _set_state(self, state, reason):
        self.reason = reason
        self.connection.lock_acquire("LinkConnectionNull._set_state()")
        try:
            if self.connection.get_state() != state:
                self.connection.update_state(state)
        finally:
            self.connection.lock_release()

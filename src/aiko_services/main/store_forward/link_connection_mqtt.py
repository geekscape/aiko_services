# Aiko Services: StoreForward link connection to a remote MQTT server
# ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
# LinkConnectionMQTT is one MQTT client for one StoreForward link.  It is
# separate from the MQTT connection of the process (main/message/mqtt.py),
# so an edge process does not depend on the remote MQTT server (P13,
# ADR-030).  The StoreForward MQTT transport publishes segments and
# receives answers on it.
#
#   link = LinkConnectionMQTT("mqtt://user@host:1883/?password_file=PATH",
#       "edge01", topics=["aikotest/store_forward/edge01/answer"],
#       on_message=handler, on_published=handler)
#   link.start()
#   accepted = link.publish(topic, payload, token)  # False: keep the data
#   on_published(token, published)  # once for each accepted message
#   link.stop()
#
# URL: mqtt://[USER@]HOST[:PORT][/?QUERY]
#   QUERY: password_file=PATH  the password, first line of the file
#          keepalive=SECONDS   default 30
#          connect_timeout=SECONDS  default 15, for TCP and for the CONNACK
#   A password in the URL is refused: a URL is easy to read in a process
#   list, a log or an environment variable
#
# Behavior (design 9.2, MVP plan Y2.1 and Y2.2) ...
# - Clean session, QoS 1 for each publish and subscribe.  The MQTT server
#   keeps no state for the link.  The sender keeps the data on its disk
# - Its own thread.  Nothing waits on the event loop, and no call waits on
#   this thread.  Only this thread calls the paho client.  Callbacks run on
#   this thread: they must not block
# - A new paho client for each connect, and the host name is resolved
#   again for each connect
# - Reconnect with a back-off and jitter, from "backoff_minimum" to
#   "backoff_maximum" seconds
# - The link is usable only when the CONNACK is accepted and every
#   subscription is confirmed.  Subscriptions are made again on each connect
# - "publish()" puts the message on a bounded queue (P9) and returns True.
#   It returns False when the link is not usable or the queue is full: the
#   caller keeps the data.  Each accepted message gets one callback
#   "on_published(token, published)": True when the MQTT server confirms it
#   (PUBACK), False when the link is lost first.  Nothing is discarded in
#   silence.  A message can arrive twice (QoS 1): the receiver must accept a
#   duplicate
#
# The state of the link is a Connection("link.LINK_ID") (main/connection.py)
# with the existing states: ConnectionState.NONE when the link is not
# usable, ConnectionState.TRANSPORT when it is.  "reason" holds why the link
# is not usable, for the log and the share of the element that owns it ...
#
#   resolve       the host name did not resolve
#   tcp           the TCP connection failed (refused, unreachable, reset)
#   timeout       no CONNACK or SUBACK before "connect_timeout"
#   refused_N     the MQTT server refused the CONNACK, for example
#                 refused_5 (not authorized) or refused_4 (bad password)
#   subscribe     the MQTT server refused a subscription
#   disconnected  the connection was lost, for example a missed keep-alive
#   stopped       stop() was called
#
# Not part of the Interface composition pattern (ADR-022): a value-carrying
# client class used by one transport, exempt as "bootstrap before
# composition" until the transport becomes a composed Interface (Phase X)
#
# To Do
# ~~~~~
# - mqtts:// with ca_file, cert_file, key_file (design 9.5, after Y8.1)
# - Metrics in the share (design section 11)

import collections
import logging
import os
import random
import socket
import threading
import time
from typing import Any, Callable, List
from urllib.parse import parse_qs, urlsplit

import paho.mqtt.client as mqtt

from aiko_services.main.connection import Connection, ConnectionState

__all__ = ["LinkConnectionMQTT", "parse_link_url"]

DEFAULT_PORT = 1883
DEFAULT_KEEPALIVE = 30.0          # seconds
DEFAULT_CONNECT_TIMEOUT = 15.0    # seconds
DEFAULT_BACKOFF_MINIMUM = 1.0     # seconds
DEFAULT_BACKOFF_MAXIMUM = 60.0    # seconds
DEFAULT_QUEUE_SIZE = 16           # accepted messages without a PUBACK
QOS = 1
_LOOP_TIMEOUT = 0.1               # seconds, one paho network loop

_LOGGER = logging.getLogger(__name__)

# --------------------------------------------------------------------------- #

def parse_link_url(link_url) -> dict:
    """Parse "mqtt://[USER@]HOST[:PORT][/?QUERY]".
    Returns {"host", "port", "username", "password", "keepalive",
    "connect_timeout"}.  Raises ValueError for a URL that is not valid"""

    if not isinstance(link_url, str):
        raise ValueError(f"link_url must be a string: {link_url!r}")
    parts = urlsplit(link_url)
    if parts.scheme != "mqtt":
        raise ValueError(
            f'link_url scheme must be "mqtt": {_redact(link_url)}')
    if not parts.hostname:
        raise ValueError(f"link_url has no host: {_redact(link_url)}")
    if parts.password is not None:
        raise ValueError("link_url must not contain a password, "
                         "use the query parameter password_file")
    try:
        port = parts.port or DEFAULT_PORT
    except ValueError:
        raise ValueError(f"link_url port is not valid: {_redact(link_url)}")

    query = {key: values[-1] for key, values in parse_qs(parts.query).items()}
    known = {"password_file", "keepalive", "connect_timeout"}
    unknown = set(query) - known
    if unknown:
        raise ValueError(f"link_url query parameter unknown: {sorted(unknown)}")

    def positive(name, default):
        value = query.get(name, default)
        try:
            value = float(value)
        except (TypeError, ValueError):
            raise ValueError(f"link_url {name} must be a number: {value}")
        if value <= 0:
            raise ValueError(f"link_url {name} must be more than 0: {value}")
        return value

    password = None
    password_file = query.get("password_file")
    if password_file:
        if not parts.username:
            raise ValueError("link_url password_file needs a user name")
        path = os.path.expanduser(password_file)
        try:
            with open(path, "r") as file:
                password = file.readline().rstrip("\r\n")
        except OSError as error:
            raise ValueError(f"link_url password_file not readable: {error}")

    return {
        "host": parts.hostname,
        "port": port,
        "username": parts.username,
        "password": password,
        "keepalive": positive("keepalive", DEFAULT_KEEPALIVE),
        "connect_timeout": positive("connect_timeout", DEFAULT_CONNECT_TIMEOUT)
    }

def _redact(link_url):
    parts = urlsplit(link_url)
    if parts.password is None:
        return link_url
    return link_url.replace(f":{parts.password}@", ":***@", 1)

def _resolve(host, port) -> str:
    """The address of "host", IPv4 first (no wait for an unrouted IPv6)"""
    addresses = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    addresses.sort(key=lambda address: address[0] != socket.AF_INET)
    return addresses[0][4][0]

# --------------------------------------------------------------------------- #

class LinkConnectionMQTT:
    def __init__(self,
        link_url: str,
        link_id: str,
        topics: List[str] = None,
        on_message: Callable[[str, bytes], None] = None,
        on_published: Callable[[Any, bool], None] = None,
        client_id: str = None,
        backoff_minimum: float = DEFAULT_BACKOFF_MINIMUM,
        backoff_maximum: float = DEFAULT_BACKOFF_MAXIMUM,
        queue_size: int = DEFAULT_QUEUE_SIZE,
        logger: logging.Logger = None):

        self.configuration = parse_link_url(link_url)  # raises ValueError
        self.link_url = link_url
        self.link_id = str(link_id)
        self.topics = list(topics or [])
        self.on_message = on_message
        self.on_published = on_published
        self.client_id = client_id
        self.backoff_minimum = float(backoff_minimum)
        self.backoff_maximum = max(float(backoff_maximum), self.backoff_minimum)
        self.queue_size = int(queue_size)
        self.logger = logger if logger else _LOGGER
        self.info = f"link {self.link_id} " \
                    f"{self.configuration['host']}:{self.configuration['port']}"

        self.connection = Connection(f"link.{self.link_id}")
        self.reason = "disconnected"
        self.metrics = {"connects": 0, "disconnects": 0, "refusals": 0,
                        "published": 0, "refused": 0,
                        "unconfirmed": 0}

        self._client = None
        self._lock = threading.Lock()
        self._outgoing = collections.deque()  # (topic, payload, token)
        self._outstanding = 0     # accepted, without on_published()
        self._inflight = {}       # paho mid -> token
        self._stop_event = threading.Event()
        self._thread = None
        self._attempt = 0         # failed connects since the last success
        self._pending_subscribes = set()
        self._session_failed = None   # reason, set by a paho callback

    # ----------------------------------------------------------------------- #
    # Public API: any thread

    def start(self):
        thread = self._thread
        if thread and thread.is_alive():
            if not self._stop_event.is_set():
                return  # already running
            # A stopped thread can be in a TCP connect for "connect_timeout"
            thread.join(self.configuration["connect_timeout"] + 1.0)
            if thread.is_alive():
                raise RuntimeError(f"{self.info}: the link thread did not stop")
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run, daemon=True,
            name=f"aiko_link_mqtt_{self.link_id}")
        self._thread.start()

    def stop(self, timeout=5.0):
        """Stop the link thread.  Does not wait longer than "timeout": a
        thread in a TCP connect stops when the connect ends"""

        self._stop_event.set()
        thread = self._thread
        if thread and thread is not threading.current_thread():
            thread.join(timeout)
        self._set_state(ConnectionState.NONE, "stopped")

    def is_connected(self) -> bool:
        return self.connection.get_state() == ConnectionState.TRANSPORT

    def publish(self, topic, payload, token=None) -> bool:
        """Accept a message to publish with QoS 1.  Returns False when the
        link is not usable or the bounded queue is full: the caller keeps
        the data and tries again later.  When True, "on_published(token,
        published)" is called once for this message"""

        with self._lock:
            if not self.is_connected() or self._outstanding >= self.queue_size:
                self.metrics["refused"] += 1
                return False
            self._outstanding += 1
            self._outgoing.append((topic, payload, token))
        return True

    def status(self) -> dict:
        """The link state, for the log and the share"""
        state = "connected" if self.is_connected() else "not_connected"
        return {"state": state, "reason": self.reason, **self.metrics}

    # ----------------------------------------------------------------------- #
    # Link thread

    def _run(self):
        while not self._stop_event.is_set():
            reason = self._session()
            if self._stop_event.is_set():
                break
            self._set_state(ConnectionState.NONE, reason)
            self._backoff_wait()
        self._set_state(ConnectionState.NONE, "stopped")

    def _backoff_wait(self):
        self._attempt += 1
        delay = min(self.backoff_maximum,
                    self.backoff_minimum * (2 ** min(self._attempt - 1, 16)))
        delay *= random.uniform(0.5, 1.0)  # jitter
        self.logger.info(f"{self.info}: not connected ({self.reason}), "
                         f"next connect in {delay:.1f} s")
        self._stop_event.wait(delay)

    def _session(self) -> str:
        """Connect, subscribe, run until the link is lost.  Returns why the
        link is not usable"""

        configuration = self.configuration
        host = configuration["host"]
        port = configuration["port"]
        timeout = configuration["connect_timeout"]
        try:
            address = _resolve(host, port)
        except OSError as error:
            self.logger.warning(f"{self.info}: host not resolved: {error}")
            return "resolve"

        client = self._create_client(timeout)
        self._session_failed = None
        self._pending_subscribes = set()
        connected = False
        try:
            try:
                client.connect(address, port,
                    keepalive=int(configuration["keepalive"]))
            except OSError as error:  # refused, unreachable, timeout, reset
                self.logger.warning(f"{self.info}: TCP connect failed: {error}")
                return "tcp"

            deadline = time.monotonic() + timeout
            while not self._stop_event.is_set():
                if connected:
                    self._send_outgoing(client)
                rc = client.loop(timeout=_LOOP_TIMEOUT)
                if self._session_failed:
                    return self._session_failed
                if rc != mqtt.MQTT_ERR_SUCCESS:
                    if connected:
                        self.logger.warning(f"{self.info}: connection lost: "
                                            f"{mqtt.error_string(rc)}")
                        return "disconnected"
                    self.logger.warning(f"{self.info}: connect failed: "
                                        f"{mqtt.error_string(rc)}")
                    return "tcp"
                if not connected:
                    if self.is_connected():
                        connected = True
                    elif time.monotonic() > deadline:
                        self.logger.warning(f"{self.info}: no CONNACK or "
                            f"SUBACK in {timeout} s")
                        return "timeout"
            return "stopped"
        finally:
            if self.is_connected():
                self._set_state(ConnectionState.NONE, "disconnected")
            with self._lock:
                self._client = None
                failed = list(self._inflight.values())
                failed += [token for _, _, token in self._outgoing]
                self._inflight.clear()
                self._outgoing.clear()
            for token in failed:
                self._published(token, False)
            if connected:
                self.metrics["disconnects"] += 1
            try:
                client.disconnect()
            except Exception:
                pass
            try:
                client.socket() and client.socket().close()
            except Exception:
                pass

    def _send_outgoing(self, client):
        while True:
            with self._lock:
                if not self._outgoing:
                    return
                topic, payload, token = self._outgoing.popleft()
            try:
                info = client.publish(topic, payload, qos=QOS, retain=False)
                rc = info.rc
            except (ValueError, OSError) as error:  # topic or payload invalid
                self.logger.warning(f"{self.info}: publish refused: {error}")
                rc = None
            if rc in (mqtt.MQTT_ERR_SUCCESS, mqtt.MQTT_ERR_NO_CONN):
                with self._lock:  # NO_CONN: the loop finds the loss next
                    self._inflight[info.mid] = token
            else:
                self._published(token, False)

    def _published(self, token, published):
        with self._lock:
            self._outstanding = max(0, self._outstanding - 1)
        if published:
            self.metrics["published"] += 1
        else:
            self.metrics["unconfirmed"] += 1
        if self.on_published:
            try:
                self.on_published(token, published)
            except Exception as error:
                self.logger.error(f"{self.info}: on_published(): {error}")

    def _create_client(self, timeout):
        client_id = self.client_id or ""
        client = mqtt.Client(client_id=client_id, clean_session=True,
            reconnect_on_failure=False)
        client._connect_timeout = timeout  # paho 1.6: TCP connect timeout
        client.max_inflight_messages_set(self.queue_size)
        username = self.configuration["username"]
        if username:
            client.username_pw_set(username, self.configuration["password"])
        client.on_connect = self._on_connect
        client.on_subscribe = self._on_subscribe
        client.on_publish = self._on_publish
        client.on_message = self._on_message
        with self._lock:
            self._client = client
        return client

    # ----------------------------------------------------------------------- #
    # paho callbacks: link thread

    def _on_connect(self, client, userdata, flags, rc):
        if rc != 0:
            self.metrics["refusals"] += 1
            self.logger.error(f"{self.info}: MQTT server refused the "
                              f"connection: {mqtt.connack_string(rc)}")
            self._session_failed = f"refused_{rc}"
            return
        if not self.topics:
            self._link_up()
            return
        for topic in self.topics:
            result, mid = client.subscribe(topic, qos=QOS)
            if result != mqtt.MQTT_ERR_SUCCESS:
                self._session_failed = "subscribe"
                return
            self._pending_subscribes.add(mid)

    def _on_subscribe(self, client, userdata, mid, granted_qos):
        if any(qos not in (0, 1, 2) for qos in granted_qos):  # 0x80: failure
            self.logger.error(f"{self.info}: MQTT server refused a "
                              f"subscription: {granted_qos}")
            self._session_failed = "subscribe"
            return
        self._pending_subscribes.discard(mid)
        if not self._pending_subscribes:
            self._link_up()

    def _on_publish(self, client, userdata, mid):
        with self._lock:
            if mid not in self._inflight:
                return
            token = self._inflight.pop(mid)
        self._published(token, True)

    def _on_message(self, client, userdata, message):
        if self.on_message:
            try:
                self.on_message(message.topic, message.payload)
            except Exception as error:
                self.logger.error(f"{self.info}: on_message(): {error}")

    def _link_up(self):
        self._attempt = 0
        self.metrics["connects"] += 1
        self.logger.info(f"{self.info}: connected")
        self._set_state(ConnectionState.TRANSPORT, None)

    def _set_state(self, state, reason):
        self.reason = reason
        self.connection.lock_acquire("LinkConnectionMQTT._set_state()")
        try:
            if self.connection.get_state() != state:
                self.connection.update_state(state)
        finally:
            self.connection.lock_release()

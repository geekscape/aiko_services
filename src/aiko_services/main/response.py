# Notes
# ~~~~~
# The reply to a request, which has many messages:
#
#   (item_count N)
#   (response (VALUE ...) ...)       N messages, with many items in each one
#
# The sender puts many items in one message, because an MQTT server drops
# messages for a slow receiver after about 1,000 of them.  The reader gives
# the part that arrived, and says if the reply is complete.  A message can be
# lost, because delivery is at-most-once (P1).
#
# The Recorder and its clients use this module.  do_request(), ECConsumer,
# ServicesCache and ListRequest can use it later (Recorder plan, section 9,
# item 26).
#
# Usage
# ~~~~~
#   def response_handler(response):
#       print(response.is_complete, response.items)
#
#   reader = ResponseReader(response_handler, timeout=5.0)
#   reader.start()
#   recorder.read(reader.topic_response, "log", ["*"], 10, "*")
#
#   send_response(topic_response, [("aiko/host/1201/0/log", 17, "text")])

from collections import namedtuple
import unicodedata
import uuid

from aiko_services.main import *
from aiko_services.main.utilities import *

__all__ = [
    "Response", "ResponseReader", "check_topic_response", "response_messages",
    "send_response"
]

MESSAGE_ITEMS = 64                   # the maximum in one message
MESSAGE_SIZE = 65_536                # characters.  One item can be larger
TIMEOUT = 5.0                        # seconds
TOPIC_SIZE = 256                     # characters

_LOGGER = aiko.logger(__name__)

# "items" has the part that arrived, if "is_complete" is False
Response = namedtuple("Response", "is_complete items")

# --------------------------------------------------------------------------- #

def check_topic_response(topic_response):
    """The topic of a reply, or a ValueError.  It comes from the bus: any
    client can name a topic that this process then publishes to"""

    error = ValueError(f"Incorrect response topic: {topic_response!r:.300}")
    if not isinstance(topic_response, str) or  \
        len(topic_response) > TOPIC_SIZE or  \
        any(character in "+#" or
            unicodedata.category(character) == "Cc"
            for character in topic_response):
        raise error
    topic_path, _, name = topic_response.rpartition("/")
    service = ServiceTopicPath.parse(topic_path)
    own = ServiceTopicPath.parse(aiko.topic_path)
    if not service or service.namespace != own.namespace or  \
        name in ("", "log", "state"):
        raise error
    return topic_response

def response_messages(items):
    """The payloads of the "(response ...)" messages, in order.  Each item is
    a list of values"""

    messages, texts, size = [], [], 0
    for item in items:
        text = generate(item[0], list(item[1:]))
        if texts and (len(texts) == MESSAGE_ITEMS or
                      size + len(text) + 1 > MESSAGE_SIZE):
            messages.append(f"(response {' '.join(texts)})")
            texts, size = [], 0
        if not texts:
            size = len("(response)")
        texts.append(text)
        size += len(text) + 1
    if texts:
        messages.append(f"(response {' '.join(texts)})")
    return messages

def send_response(topic_response, items):
    """Publish a reply.  False if there is no connection, because publish()
    can wait for one, for each message"""

    if not aiko.connection.is_connected(ConnectionState.TRANSPORT):
        return False
    messages = response_messages(items)
    aiko.message.publish(topic_response, f"(item_count {len(messages)})")
    for message in messages:
        aiko.message.publish(topic_response, message)
    return True

# --------------------------------------------------------------------------- #

class ResponseReader:
    """Reads one reply, on a topic of its own.  Two replies on one topic, for
    example to a request and to its retry, mix.

    "response_handler(Response)" is called one time, on the event-loop
    thread: when the reply is complete, or after "timeout" seconds"""

    def __init__(self, response_handler, timeout=TIMEOUT):
        self.topic_response =  \
            f"{aiko.topic_path}/response_{uuid.uuid4().hex[:16]}"
        self._response_handler = response_handler
        self._timeout = timeout
        self._is_running = False
        self._item_count = None      # until "(item_count N)" arrives
        self._received = 0
        self._items = []

    def start(self):
        """Call it before the request is sent"""

        self._is_running = True
        aiko.process.add_message_handler(
            self._message_handler, self.topic_response)
        event.add_timer_handler(self._timeout_timer, self._timeout)

    def stop(self):
        """The response handler is not called after this"""

        if self._is_running:
            self._is_running = False
            aiko.process.remove_message_handler(
                self._message_handler, self.topic_response)
            event.remove_timer_handler(self._timeout_timer)

    def _message_handler(self, _aiko, topic, payload_in):
        if not self._is_running:
            return
        try:
            command, arguments = parse(payload_in, dictionaries_flag=False)
            if command == "item_count":
                item_count, = arguments
                item_count = int(item_count)
                if item_count < 0:
                    raise ValueError(f"item_count: {item_count}")
                if self._item_count is None:
                    self._item_count = item_count
            elif command == "response":
                self._received += 1
                self._items.extend(arguments)
        except (TypeError, ValueError) as error:
            _LOGGER.warning(f"Message on {topic} is ignored: {error}")
            return
        if self._item_count is not None and  \
            self._received >= self._item_count:
            self._finish(True)

    def _timeout_timer(self):
        if self._is_running:
            self._finish(False)

    def _finish(self, is_complete):
        self.stop()
        self._response_handler(Response(is_complete, self._items))

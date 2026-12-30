#!/usr/bin/env python3
#
# Usage
# ~~~~~
# AIKO_LOG_LEVEL=DEBUG ./discovery.py start &
#
# export AIKO_DISCOVERY_TIMEOUT=5.0  # seconds for remote WAN hosts (optional)
#
# AIKO_LOG_LEVEL=DEBUG ./discovery.py test_discovery
#   Add:    name: topic_path
#   Remove: name: topic_path
#
# AIKO_LOG_LEVEL=DEBUG ./discovery.py test_command [argument]
#   Command: argument
#
# AIKO_LOG_LEVEL=DEBUG ./discovery.py test_request [request]
#   Response: [("request", [])]
#
# To Do
# ~~~~~
# - For consistency, rename "start" subcommand to "run", implement "exit"
#
# - Design, implement and use Dependency and Category (for groups ?)
#
# * Fix: Use of do_request(), before starting, may need to wait for ...
#        Connection.is_connected(ConnectionState.REGISTRAR) ?
#
# * Timeouts: do_command() and do_request() accept "timeout" (seconds) or
#   use AIKO_DISCOVERY_TIMEOUT.  Default is no timeout (wait indefinitely)
#   - Consider a default timeout for command line tools (terminate=True)
#
# * Improve ExampleImpl.request() by implementing DiscoveryResponse
# * Improve ExampleImpl.request() to handle multiple response items
#
# - Consolidate "proxy.py" (used by "actor.py") and "get_service_proxy()"
#   - See "_proxy_post_message()" below
#
# - Refactor ServiceDiscovery into an Interface and Implementation ?
#
# * Make Service/ActorDiscovery and get_actor_mqtt() more convenient
#   * Integrate with do_discovery(), do_command() and do_request()
#   * Also, support a cache or remote Service/Actor proxies, use LRUCache
#
# * Improve get_actor_mqtt() and make_proxy_mqtt() to be re-usable
#   * Can just replace target_service_topic_in or target_topic_in
#     without have to call get_public_methods() on the Interface or Class
#
# * Refactor current code into ServiceDiscovery
#   * ServiceDiscovery should handle multiple simultaneous ServiceFilters
#
# * Design Pattern for creating Actors of different types, e.g MQTT, ROS2 or Ray
#
# - Replace Actor topic with Actor name ... and name can be the topic
#   - Will need to support multiple Actors running in the same process !
#
# * Once Service protocol matching is properly implemented ...
#     Replace Service tag "actor=name" marking Actors with
#     matching via Service protocol "{SERVICE_PROTOCOL_AIKO}/actor:0"
#
#------------------------------------------------------------------------------
# def create_actor(actor_class, actor_type, actor_uuid,
#     actor_check = True, actor_init_args = {}, daemon = False,
#     max_concurrency = _MAX_CONCURRENCY, resources = None):
#
# delete_actor(name, wait = False, force = False):
#
# get_actor(name,
#     exit_not_found = False, fail_not_found = True, wait_time = None):

from abc import abstractmethod
import click
from inspect import getmembers, isfunction
import os

from aiko_services.main import *
from aiko_services.main.utilities import *

__all__ = [
    "ServiceDiscovery", "ActorDiscovery",
    "PipelineElementDiscovery", "PipelineDiscovery",
    "do_command", "do_discovery", "do_request", "get_service_proxy"
]

_VERSION = 0

ACTOR_TYPE = "discovery"
PROTOCOL = f"{SERVICE_PROTOCOL_AIKO}/{ACTOR_TYPE}:{_VERSION}"

_RESPONSE_TOPIC = f"{aiko.topic_in}"

_TIMEOUT_DEFAULT = 1.0  # seconds
_TIMEOUT_ENVIRONMENT_VARIABLE = "AIKO_DISCOVERY_TIMEOUT"  # seconds
_TIMEOUT_EXIT_STATUS = 1

_LOGGER = aiko.logger(__name__)

# --------------------------------------------------------------------------- #

class ServiceDiscovery:
    def __init__(self, service):
        self.services_cache = services_cache_create_singleton(service)

    def add_handler(self, service_change_handler, filter):
        self.services_cache.add_handler(service_change_handler, filter)

    def remove_handler(self, service_change_handler, filter):
        self.services_cache.remove_handler(service_change_handler, filter)

#   def terminate(self):
#       self.stop()

# TODO: Update to use ServiceFields.name, rather than "actor=name" tag
#   def get_actor_mqtt(self, name):
#       actor_topic = ".".join(name.split(".")[:-1])  # WIP: Actor name
#       services = self.services_cache.get_services()
#       raise Exception("Broken: get_actor_mqtt()")  # REVIEW FIXME
#       services = services.filter_by_name(name)
#       actor = services.get(name)
#       return actor

# TODO: Currently unused
#   def share_actor_mqtt(self, filter):
#       services = self.services_cache.get_services()
#       actors = services.filter_by_attributes(filter)
#       return actors

class ActorDiscovery(ServiceDiscovery):
    pass

class PipelineElementDiscovery(ActorDiscovery):
    pass

class PipelineDiscovery(PipelineElementDiscovery):
    pass

# def _proxy_post_message(
#   proxy_name, actual_object, actual_function,
#   actual_function_name, *args, **kwargs):
#
#   actual_object._post_message.remote(
#       actor.Topic.IN, actual_function_name, args
#   )

# --------------------------------------------------------------------------- #

# def create_actor_mqtt(
#   actor_class, name, actor_init_args={}, resources=None, daemon = True):
#   pass

# def delete_actor_mqtt(actor):
#   actor.terminate()

def _get_public_method_names(protocol_class):
    if isinstance(protocol_class, str):
        raise ValueError(
            f"{protocol_class} is a String, should be a Class reference ?")
    public_method_names = [
        method_name
        for method_name, method in getmembers(protocol_class, isfunction)
        if not method_name.startswith("_")
    ]
    if len(public_method_names) == 0:
        raise ValueError(f"Class {protocol_class} has no public methods")
    return public_method_names

def _make_service_proxy(target_topic_in, public_method_names):
    class ServiceRemoteProxy():
        def is_local(self):
            return False

    def _proxy_send_message(method_name):
        def closure(*args, **kwargs):
            arguments = args if not kwargs else [args[0], kwargs]
            payload = generate(method_name, arguments)
            aiko.message.publish(target_topic_in, payload)
        return closure

    service_remote_proxy = ServiceRemoteProxy()
    for method_name in public_method_names:
        setattr(service_remote_proxy,
            method_name, _proxy_send_message(method_name))
    return service_remote_proxy

def get_service_proxy(service_topic, protocol_class):
    public_methods = _get_public_method_names(protocol_class)
    service_proxy = _make_service_proxy(service_topic, public_methods)
    return service_proxy

# --------------------------------------------------------------------------- #

def do_discovery(
    service_interface, service_filter,
    discovery_add_handler=None, discovery_remove_handler=None):

    def service_discovery_handler(command, service_details):
        if command == "add":
            topic_path = f"{service_details[0]}/in"
            service = get_service_proxy(topic_path, service_interface)
            if discovery_add_handler:
                discovery_add_handler(service_details, service)
        elif command == "remove":
            if discovery_remove_handler:
                discovery_remove_handler(service_details)

    service_discovery = ServiceDiscovery(aiko.process)
    service_discovery.add_handler(service_discovery_handler, service_filter)
    return service_discovery, service_discovery_handler

# Timeout in seconds: None uses AIKO_DISCOVERY_TIMEOUT, if that is defined.
# A timeout of 0 (or less) means no timeout, i.e wait indefinitely

def _get_timeout(timeout):
    if timeout is None:
        timeout_value = os.environ.get(_TIMEOUT_ENVIRONMENT_VARIABLE)
        if timeout_value:
            try:
                timeout = float(timeout_value)
            except ValueError:
                _LOGGER.warning(f"{_TIMEOUT_ENVIRONMENT_VARIABLE} must be "
                                f"a number: {timeout_value}")
    if timeout is not None and timeout > 0:
        return timeout
    return None

def _timeout_expired(diagnostic, timeout_handler, terminate):
    if timeout_handler:
        timeout_handler()
    else:
        print(diagnostic)
    if terminate:
        aiko.process.terminate(_TIMEOUT_EXIT_STATUS)

def do_command(
    service_interface, service_filter,
    command_handler, terminate=False, timeout=None, timeout_handler=None):

    timeout = _get_timeout(timeout)
    discovered = False

    def discovery_add_handler(service_details, service):
        nonlocal discovered
        if not discovered:
            discovered = True
            event.remove_timer_handler(waiting_timer_handler)
            if timeout:
                event.remove_timer_handler(timeout_timer_handler)
        command_handler(service)
        if terminate:
            aiko.process.terminate()

    def waiting_timer_handler():
        event.remove_timer_handler(waiting_timer_handler)
        print(f"Waiting for {service_filter.summary()}")

    def timeout_timer_handler():
        event.remove_timer_handler(timeout_timer_handler)
        if not discovered:
            service_discovery.remove_handler(
                service_discovery_handler, service_filter)
            diagnostic = f"Timeout: {timeout} seconds waiting for "  \
                         f"{service_filter.summary()}"
            _timeout_expired(diagnostic, timeout_handler, terminate)

    event.add_timer_handler(waiting_timer_handler, _TIMEOUT_DEFAULT)
    if timeout:
        event.add_timer_handler(timeout_timer_handler, timeout)
    service_discovery, service_discovery_handler = do_discovery(
        service_interface, service_filter, discovery_add_handler)

# The "timeout" covers both Service discovery and receiving the response

def do_request(
    service_interface, service_filter,
    request_handler, response_handler, response_topic, terminate=False,
    timeout=None, timeout_handler=None):

    timeout = _get_timeout(timeout)
    item_count = None    # until "(item_count N)" arrives, no reply is complete
    items_received = 0
    response = []
    finished = False

# TODO: The "response_handler" should implement the DiscoveryResponse interface
#       Use remote function calls, rather than message payload parsing !

    def response_handler_internal(_aiko, topic, payload_in):
        nonlocal item_count, items_received, response, finished

        if finished:
            return
        try:
            command, arguments = parse(payload_in)
        except ValueError as value_error:
            _LOGGER.warning(f"Response on {topic} does not parse, "
                            f"so it is dropped: {value_error}")
            return
        if command == "item_count" and len(arguments) == 1:
            item_count = int(arguments[0])
            items_received = 0
            response = []
        elif item_count is None:
            return
        elif command == "response" and items_received < item_count:
            response.append(arguments)
            items_received += 1
        if items_received == item_count:
            finished = True
            if timeout:
                event.remove_timer_handler(timeout_timer_handler)
            response_handler(response)
            if terminate:
                aiko.process.terminate()

    def timeout_timer_handler():
        nonlocal finished
        event.remove_timer_handler(timeout_timer_handler)
        if not finished:
            finished = True
            diagnostic = f"Timeout: {timeout} seconds waiting for a "  \
                         f"response from {service_filter.summary()}"
            _timeout_expired(diagnostic, timeout_handler, terminate)

    if timeout:
        event.add_timer_handler(timeout_timer_handler, timeout)
    aiko.process.add_message_handler(response_handler_internal, response_topic)
    do_command(service_interface, service_filter, request_handler,
        terminate=False, timeout=0)  # do_request() handles the timeout

# --------------------------------------------------------------------------- #

class DiscoveryResponse(Actor):  # TODO: Improve and make part of the API ?
    Interface.default("DiscoveryResponse", None)

    @abstractmethod
    def item_count(self, count):
        pass

    @abstractmethod
    def response(self, payload):
        pass

class Example(Actor):
    Interface.default("Example", "aiko_services.main.discovery.ExampleImpl")

    @abstractmethod
    def command(self, argument):
        pass

    @abstractmethod
    def request(self, topic_path_response, request):
        pass

class ExampleImpl(Example):
    def __init__(self, context):
        context.call_init(self, "Actor", context)
        self.share["source_file"] = f"v{_VERSION}⇒ {__file__}"

    def command(self, argument):
        print(f"Command: {argument}")

    def request(self, topic_path_response, request):
        service = get_service_proxy(topic_path_response, DiscoveryResponse)
        service.item_count(1)
        service.response(request)

# --------------------------------------------------------------------------- #

@click.group()

def main():
    """Discovery example

    \b
    export AIKO_DISCOVERY_TIMEOUT=5.0  # seconds for remote WAN hosts (optional)
    """
    pass

@main.command(help="Example start")

def start():
    tags = ["ec=true"]
    init_args = actor_args(ACTOR_TYPE, protocol=PROTOCOL, tags=tags)
    discovery = compose_instance(ExampleImpl, init_args)
    discovery.run()

@main.command(name="test_discovery", help="Example do_discovery()")

def test_discovery():
    def discovery_add_handler(service_details, service):
        print(
            f"Add:    {service_details[1]}: {service_details[0]}")

    def discovery_remove_handler(service_details):
        print(
            f"Remove: {service_details[1]}: {service_details[0]}")

    service_discovery, service_discovery_handler =  \
        do_discovery(
            Example, ServiceFilter("*", "*", "*", "*", "*", "*"),
            discovery_add_handler, discovery_remove_handler)
    aiko.process.run()

@main.command(name="test_command", help="Example do_command()")
@click.argument("argument", default="argument", required=False)

def test_command(argument):
    do_command(Example, ServiceFilter("*", "*", PROTOCOL, "*", "*", "*"),
        lambda discovery: discovery.command(argument), terminate=True)
    aiko.process.run(loop_when_no_handlers=True)  # Keep event loop running

@main.command(name="test_request", help="Example do_request()")
@click.argument("request", default="request", required=False)

def test_request(request):
    def response_handler(response):
        print(f"Response: {response}")

    do_request(Example, ServiceFilter("*", "*", PROTOCOL, "*", "*", "*"),
        lambda discovery: discovery.request(_RESPONSE_TOPIC, request),
        response_handler, _RESPONSE_TOPIC, terminate=True)
    aiko.process.run(loop_when_no_handlers=True)  # Keep event loop running

if __name__ == "__main__":
    main()

# --------------------------------------------------------------------------- #

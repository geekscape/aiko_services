# Aiko Services tests: one test leaves nothing behind for the next one
# ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
# Tests of the fixture in "conftest.py".  The first test leaves one of each
# resource behind, deliberately, and the second one examines the process.
#
# Usage
# ~~~~~
# pytest src/aiko_services/tests/unit/test_isolation.py

import os

from aiko_services.main import (
    ActorImpl, actor_args, aiko, compose_instance, event
)

_LITERAL, _WILDCARD = "aikotest/isolation", "aikotest/isolation/#"
_before = {}

def _handler(*_):
    pass

def _state():
    process = aiko.process
    return {
        "binary": set(process._message_handlers_binary_topics),
        "directory": os.getcwd(),
        "mailboxes": set(event.mailboxes),
        "services": set(process._services),
        "topics": set(process._message_handlers),
        "wildcards": list(process._message_handlers_wildcard_topics)}

def test_1_leaves_each_resource_behind(tmp_path):
    _before.update(_state())

    compose_instance(ActorImpl, actor_args("isolation"))
    aiko.process.add_message_handler(_handler, _LITERAL, binary=True)
    aiko.process.add_message_handler(_handler, _WILDCARD)
    event.add_timer_handler(_handler, 60.0)
    os.chdir(tmp_path)

    after = _state()
    assert all(after[name] != _before[name] for name in after)

def test_2_has_a_clean_process():
    if _before:                                      # not if it runs alone
        assert _state() == _before
    current = event.event_list.head
    while current:
        assert current.handler is not _handler
        current = current.next

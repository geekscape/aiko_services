# Usage
# ~~~~~
# pytest src/aiko_services/tests/unit
# AIKO_TEST_REPORT_LEAKS=1 pytest src/aiko_services/tests/unit  # list leaks
#
# Unit test isolation for the event loop.  The event loop is process-global:
# a timer or a mailbox that one test registers and leaves behind stays
# registered for every later test.  Each composed Actor adds two mailboxes,
# and Leases, Pipelines, Registrars and other Services add timers, so a full
# unit run accumulated about 490 mailboxes and 70 timers.  Every event loop
# pass visits them all, so a later test that runs the real event loop was
# slower in a full run than alone, and a timing test failed only in full
# runs on a Raspberry Pi 4.
#
# The autouse fixture below restores the event loop's registrations after
# each test: it removes the timers (matched by identity, never by handler,
# so that a timer registered earlier with the same handler is kept) and the
# mailboxes that the test added.  Queue and flatout handlers are not
# touched, because aiko.process registers its message queue handler once,
# in the first test that initializes the process, and never again.  Its
# handler for the Registrar topic is also kept, for the same reason.
#
# It also restores the message handlers and the Services of aiko.process, and
# the current directory.  A wildcard topic that a test left behind gave later
# tests each message several times, and those tests passed when run alone.
#
# This implements the constitution's rule "Fixtures reset process-global
# state" (e_06_TestingStrategy).  A test should still release what it
# registers.  AIKO_TEST_REPORT_LEAKS=1
# lists the tests that leave timers, mailboxes or message topics behind, at
# the end of the run, so that a leak can be fixed where it starts.
#
# To Do
# ~~~~~
# - Fix the leaking tests at their source, then make a leak a failure

import os

import pytest

from aiko_services.main import aiko, event

_REPORT_LEAKS = os.environ.get("AIKO_TEST_REPORT_LEAKS", "").lower() in (
    "1", "true", "yes")
_leaks = []                      # (nodeid, timer names, mailbox names)

def _message_registrations():
    """The message handlers of aiko.process, in its three collections"""

    process = aiko.process
    return ({topic: list(handlers)
             for topic, handlers in process._message_handlers.items()},
            {topic: list(handlers) for topic, handlers in
             process._message_handlers_binary_topics.items()},
            list(process._message_handlers_wildcard_topics))

def _restore_message_registrations(before):
    """The topics that the test changed.  The collections stay the same
    objects, because the message layer holds a reference to them"""

    after = _message_registrations()
    topic_boot = aiko.TOPIC_REGISTRAR_BOOT
    handler_boot = aiko.process.on_registrar
    if handler_boot in after[0].get(topic_boot, []):
        before[0].setdefault(topic_boot, [handler_boot])   # see above
    if after == before:
        return []
    process = aiko.process
    for collection, contents in zip((process._message_handlers,
        process._message_handlers_binary_topics), before):
        collection.clear()
        collection.update(contents)
    process._message_handlers_wildcard_topics[:] = before[2]
    return sorted(topic for topic in {**before[0], **after[0]}
                  if before[0].get(topic) != after[0].get(topic))  \
        or ["wildcard or binary topics"]

def _timer_events():
    events = []
    current = event.event_list.head
    while current:
        events.append(current)
        current = current.next
    return events

def _timer_name(timer_event):
    handler = timer_event.handler
    owner = getattr(handler, "__self__", None)
    name = getattr(handler, "__name__", repr(handler))
    return f"{type(owner).__name__}.{name}" if owner is not None else name

def _remove_timer_event(timer_event):
    """Remove this Event, not the first Event with the same handler"""

    if event.event_list._remove(lambda current: current is timer_event):
        event._handler_count -= 1

@pytest.fixture(autouse=True)
def restore_event_loop_registrations(request):
    timers_before = _timer_events()   # held, so that ids are not reused
    timer_ids_before = {id(timer_event) for timer_event in timers_before}
    mailboxes_before = set(event.mailboxes)
    messages_before = _message_registrations()
    services_before = set(aiko.process._services)
    directory_before = os.getcwd()

    yield

    os.chdir(directory_before)
    leaked_topics = _restore_message_registrations(messages_before)
    for service_id in set(aiko.process._services) - services_before:
        del aiko.process._services[service_id]

    leaked_timers = [timer_event for timer_event in _timer_events()
                     if id(timer_event) not in timer_ids_before]
    leaked_mailboxes = [name for name in event.mailboxes
                        if name not in mailboxes_before]
    if _REPORT_LEAKS and (
        leaked_timers or leaked_mailboxes or leaked_topics):
        _leaks.append((request.node.nodeid,
                       sorted(_timer_name(timer) for timer in leaked_timers),
                       leaked_mailboxes, leaked_topics))
    for timer_event in leaked_timers:
        _remove_timer_event(timer_event)
    for mailbox_name in leaked_mailboxes:
        event.remove_mailbox_handler(None, mailbox_name)

def pytest_terminal_summary(terminalreporter):
    if not _REPORT_LEAKS:
        return
    terminalreporter.section("event loop registrations left behind")
    if not _leaks:
        terminalreporter.write_line("none")
    for nodeid, timers, mailboxes, topics in _leaks:
        terminalreporter.write_line(
            f"{nodeid}: {len(timers)} timers {timers}, "
            f"{len(mailboxes)} mailboxes, {len(topics)} topics")

#!/usr/bin/env python3
#
# Aiko Services: Recorder command line
# ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
# Usage
# ~~~~~
# aiko_recorder [run] [OPTIONS] [TOPIC_PATH_FILTER]
# aiko_recorder exit
# aiko_recorder list [-b] [SOURCE ...]
# aiko_recorder read [-b] [-f] [-n COUNT] [--since TIME] [SOURCE ...]
# aiko_recorder doctor [--quick] [--json]
#
#   aiko_recorder read                              # newest 10 records
#   aiko_recorder read -n 50 -f                     # newest 50, then follow
#   aiko_recorder read --level WARNING -n all "aiko/robbie/+/+/log"
#   aiko_recorder read --since 15m --grep "timeout"
#   aiko_recorder read -b --since 3d --level ERROR  # with no Recorder
#
# Notes
# ~~~~~
# "list" and "read" ask the running Recorder.  Only "--bootstrap", "-b", uses
# the store directly, and no command changes to it by itself.  It reads the
# files with no lock and writes nothing, so it is safe while a Recorder runs.
#
# The records go to the standard output, and each other message goes to the
# standard error.  The exit status is 1 if the result is not complete.

from collections import deque
import base64
from datetime import datetime, timedelta, timezone
import json
import os
import re
import shutil
import time
import uuid

import click

from aiko_services.main import *
from aiko_services.main.log_model import (
    LEVELS, LogModel, is_level, is_mark, live_record, log_line, reply_record
)
from aiko_services.main.record_store import (
    BEGINNING, FLAG_ABSENT, FLAG_BINARY, KINDS, RecordStoreFileImpl,
    STORE_VERSION, is_store_locked, record_store_args, store_version
)
from aiko_services.main.recorder import (
    COUNT_MAXIMUM, LRU_CACHE_SIZE, PROTOCOL, REPLY_LIMIT, RING_BUFFER_SIZE,
    SERVICE_TYPE, STORAGE_FREE, STORE_URL, WRITE_PERIOD, Recorder, open_store,
    reply_item, run_recorder, source_names, store_directory
)
from aiko_services.main.response import ResponseReader
from aiko_services.main.utilities import *

__all__ = ["main"]

CLOCK_MARGIN = 60.0                  # seconds between the clocks of two hosts
FOLLOW_PERIOD = 0.5                  # seconds between reads of the store
READ_SIZE = 10_000                   # records in one read of the store
TIMEOUT = 5.0                        # seconds, which include the discovery

USE_STORE = 'Use "--bootstrap", "-b", to read the store of this host directly'

_AGE_UNITS = {"s": 1, "m": 60, "h": 3600, "d": 86_400}
_RE_AGE = re.compile(r"(\d+(?:\.\d+)?)([smhd])")
_RE_TIME_OF_DAY = re.compile(r"(\d{1,2}):(\d{2})(?::(\d{2}))?")

# --------------------------------------------------------------------------- #
# Values of the options

class CountType(click.ParamType):
    name = "count"

    def convert(self, value, parameter, context):
        if value == "all" or isinstance(value, int):
            return value
        if not value.isdecimal() or int(value) < 1:
            self.fail(f'{value!r} is not 1 or more, or "all"')
        return int(value)

class PatternType(click.ParamType):
    name = "regular expression"

    def convert(self, value, parameter, context):
        try:
            re.compile(value)
        except re.error as error:
            self.fail(f"{value!r}: {error}")
        return value

def parse_time(text, utc=False, now=None):
    """(datetime, age in seconds or None) for an age, a time of today, or a
    date/time.  With no zone, it is local time, or UTC if "utc" """

    now = now or datetime.now(tz=timezone.utc)
    try:
        age = _RE_AGE.fullmatch(text)
        if age:
            seconds = float(age[1]) * _AGE_UNITS[age[2]]
            return now - timedelta(seconds=seconds), seconds
        time_of_day = _RE_TIME_OF_DAY.fullmatch(text)
        if time_of_day:
            hour, minute, second = (int(part or 0)
                                    for part in time_of_day.groups())
            today = now if utc else now.astimezone()
            return today.replace(hour=hour, minute=minute, second=second,
                microsecond=0, tzinfo=timezone.utc if utc else None,
                ).astimezone(timezone.utc), None
        moment = datetime.fromisoformat(re.sub("Z$", "+00:00", text))
        if utc and moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
        return moment.astimezone(timezone.utc), None
    except (OverflowError, ValueError):
        raise click.BadParameter(f'{text!r} is not an age such as "15m", '
            '"2h" or "3d", a time such as "09:00", or a date/time') from None

class RecordFilter:
    """The options that select records.  A mark has a time, but no level and
    no text of its own, so "level" and "grep" do not hide it"""

    def __init__(self, since=None, until=None, level=None, grep=None,
        ignore_case=False):

        self.since, self.until = (
            moment and moment.isoformat(timespec="microseconds")
            for moment in (since, until))
        self.level = level
        self.pattern = re.compile(
            grep, re.IGNORECASE if ignore_case else 0) if grep else None

    def is_used(self):
        return any((self.since, self.until, self.level, self.pattern))

    def __call__(self, record):
        if record.at != "*" and (
            self.since and record.at < self.since or
            self.until and record.at > self.until):
            return False
        return is_mark(record) or (
            (not self.level or is_level(record, self.level)) and
            (not self.pattern or bool(self.pattern.search(record.text))))

def newest(records, count):
    """The newest "count" records, and the marks after the oldest of them"""

    kept, usual = deque(), 0
    for record in records:
        kept.append(record)
        usual += not is_mark(record)
        while usual > count or usual == count and is_mark(kept[0]):
            usual -= not is_mark(kept.popleft())
    return list(kept)

# --------------------------------------------------------------------------- #
# Output

class Output:
    """Shows records, as text or as one JSON object on each line"""

    def __init__(self, utc=False, number=False, source=True, is_json=False):
        self.utc = utc
        self.number = number
        self.source = source
        self.is_json = is_json

    def records(self, records):
        for record in records:
            click.echo(self._json(record) if self.is_json else log_line(
                record, self.utc, self.number, self.source))

    @staticmethod
    def _json(record):
        values = {
            "type": record.flag if is_mark(record) else "record",
            "kind": record.kind, "source": record.source,
            "number": record.number, "time": record.at, "key": record.key}
        if record.flag == FLAG_ABSENT:
            values["count"] = int(record.text)
        elif not is_mark(record):
            values["text"] = record.text
            values["flag"] = record.flag
        return json.dumps({name: value for name, value in values.items()
                           if value is not None}, ensure_ascii=False)

    def sources(self, rows):
        """(KIND, SOURCE, COUNT, FIRST, LAST) for each source"""

        if self.is_json:
            for row in rows:
                click.echo(json.dumps(dict(zip(
                    ("kind", "source", "count", "first", "last"), row)),
                    ensure_ascii=False))
            return
        lines = [("KIND", "COUNT", "FIRST", "LAST", "SOURCE")]
        lines += [(kind, str(count), display_time(first, self.utc),
                   display_time(last, self.utc), source)
                  for kind, source, count, first, last in rows]
        widths = [max(map(len, column)) for column in zip(*lines)]
        for line in lines:
            click.echo("  ".join(
                value.ljust(width) for value, width in zip(line, widths)
                ).rstrip())

def report(text):
    click.echo(text, err=True)

# --------------------------------------------------------------------------- #
# Through the Recorder

def run_event_loop():
    """How it ended: "finished", "Ctrl-C" or "no server" """

    try:
        aiko.process.run(loop_when_no_handlers=True)
    except KeyboardInterrupt:
        return "Ctrl-C"
    except SystemExit as error:
        return "Ctrl-C" if "KeyboardInterrupt" in str(error) else "no server"
    return "finished"

class Variables:
    """Reads some shared variables of a Recorder, one time.  They arrive as
    text, in the dictionary "values" """

    def __init__(self, values):
        self._values = values
        self._topic = f"{aiko.topic_path}/variables_{uuid.uuid4().hex[:16]}"
        aiko.process.add_message_handler(self._handler, self._topic)

    def request(self, topic_path, names):
        aiko.message.publish(f"{topic_path}/control",
            generate("share", [self._topic, 0, names]))

    def _handler(self, _aiko, topic, payload_in):
        try:
            command, arguments = parse(payload_in)
        except ValueError:
            return
        if command == "add" and len(arguments) == 2:
            self._values[arguments[0]] = arguments[1]

class Session:
    """One use of the running Recorder: discover it, send the requests, and
    give each reply to its handler.  The timeout includes the discovery.

    run() gives the exit status.  finish() ends it"""

    def __init__(self, timeout):
        self.status = 0
        self.variables = {}          # of the Recorder, which can be absent
        self._is_finished = False
        self._requests = []          # (function, arguments, reader or None)
        self._timeout = timeout
        self._topic_path = None      # of the Recorder
        self._variables = Variables(self.variables)

    def request(self, function, arguments, response_handler):
        self._requests.append((function, arguments, ResponseReader(
            lambda response: self._reply(response, response_handler),
            self._timeout)))

    def send(self, function):
        """A request that has no reply"""

        self._requests.append((function, [], None))

    def _reply(self, response, response_handler):
        if not self._is_finished:
            if self._topic_path is None:
                self._no_recorder()
            else:
                self._guard(response_handler, response)

    def _guard(self, function, *arguments):
        """The reader of the output can end, as "head" does"""

        try:
            function(*arguments)
        except BrokenPipeError:
            os.dup2(os.open(os.devnull, os.O_WRONLY), 1)
            self.finish()

    def _no_recorder(self):
        event.remove_timer_handler(self._no_recorder)
        report(f"Error: no Recorder answered in {self._timeout:g} seconds.  "
               f"{USE_STORE}")
        self.finish(1)

    def finish(self, status=0):
        self.status = max(self.status, status)
        self._is_finished = True
        aiko.process.terminate()

    def live(self, topic_filters, live_handler):
        """Give each message on these topics to the handler"""

        def message_handler(_aiko, topic, payload_in):
            if not self._is_finished:
                self._guard(live_handler, topic, payload_in)
        for topic_filter in topic_filters:
            aiko.process.add_message_handler(
                message_handler, topic_filter, binary=True)

    def _add_handler(self, service_details, recorder):
        if self._topic_path is not None:
            return                             # one Recorder is sufficient
        self._topic_path = service_details[0]
        self._variables.request(
            self._topic_path, ["reply_limit", "storage.state"])
        for function, arguments, reader in self._requests:
            if reader:
                arguments = [reader.topic_response, *arguments]
            getattr(recorder, function)(*arguments)
        if not any(reader for _, _, reader in self._requests):
            event.remove_timer_handler(self._no_recorder)
            self.finish()

    def run(self):
        readers = [reader for _, _, reader in self._requests if reader]
        for reader in readers:
            reader.start()
        if not readers:
            event.add_timer_handler(self._no_recorder, self._timeout)
        do_discovery(
            Recorder, ServiceFilter(protocol=PROTOCOL), self._add_handler)
        end = run_event_loop()
        if end == "Ctrl-C":
            return max(self.status, 130)
        if end == "no server" and not self._is_finished:
            report(f"Error: no connection to the MQTT server.  {USE_STORE}")
            return 1
        return self.status

    def is_correct(self, response):
        """False if the reply is empty because the Recorder refused"""

        state = self.variables.get("storage.state")
        if not response.items and response.is_complete and  \
            state in ("none", "stopped", "fault"):
            report("Error: the Recorder gives no records, because its "
                   f'"storage.state" is "{state}".  {USE_STORE}')
            return False
        return True

    def reply_limit(self):
        try:
            return int(self.variables["reply_limit"])
        except (KeyError, TypeError, ValueError):
            return REPLY_LIMIT

def list_from_recorder(kinds, sources, timeout, output):
    session = Session(timeout)
    rows = {}

    def handler(kind, response):
        if not response.is_complete:
            report("Error: the reply of the Recorder is not complete")
            session.finish(1)
            return
        if not session.is_correct(response):
            session.finish(1)
            return
        rows[kind] = [(kind, source, int(count), first, last)
                      for source, count, first, last in response.items]
        if len(rows) == len(kinds):
            output.sources([row for kind in kinds for row in rows[kind]])
            session.finish()

    for kind in kinds:
        session.request("list", [kind, sources],
            lambda response, kind=kind: handler(kind, response))
    return session.run()

def read_from_recorder(kind, sources, count, record_filter, duration, follow,
    timeout, output):

    session = Session(timeout)
    model = LogModel()
    is_limited = count == "all" or count > COUNT_MAXIMUM or  \
        record_filter.is_used()

    def handler(response):
        records = []
        for item in response.items:
            try:
                records.append(reply_record(kind, item))
            except ValueError as error:
                report(f"Error: {error}")
        arrived = sum(not is_mark(record) for record in records)
        status = 0 if session.is_correct(response) else 1
        records = model.earlier(records)
        records = [record for record in records if record_filter(record)]
        shown = sum(not is_mark(record) for record in records)
        if count != "all":
            records = newest(records, count)
        output.records(records)
        if not response.is_complete:
            report("Error: the reply of the Recorder is not complete.  "
                   f"{arrived} records arrived")
            status = 1
        elif arrived >= session.reply_limit() and  \
            (count == "all" or shown < count):
            report(f"Only the newest {arrived} records were examined, because "
                   f'"reply_limit" is {session.reply_limit()}.  {USE_STORE}')
        session.status = max(session.status, status)
        if not follow:
            session.finish()

    def live_handler(topic, payload):
        flag = None
        try:
            text = payload.decode("utf-8")
        except UnicodeDecodeError:
            text, flag = base64.b64encode(payload).decode(), FLAG_BINARY
        at = datetime.now(tz=timezone.utc).isoformat(timespec="microseconds")
        output.records(record for record in model.live(
            live_record(topic, text, at, flag)) if record_filter(record))

    if follow:                       # before the request, so none is lost
        session.live(topic_filter_cover(sources if sources != ["*"]
            else [f"{get_namespace()}/+/+/+/log"]), live_handler)
    session.request("read", [kind, sources, "*" if is_limited else count,
        duration], handler)
    status = session.run()
    return session.status if follow and status == 130 else status

# --------------------------------------------------------------------------- #
# From the store: "--bootstrap"

def open_store_to_read(store_url):
    """The store, with no lock.  Nothing is written.  The current directory
    becomes the directory of the store"""

    directory = store_directory(store_url)
    if not os.path.isdir(directory):
        raise ValueError(f'There is no store in "{directory}"')
    os.chdir(directory)
    return compose_instance(
        RecordStoreFileImpl, record_store_args(None, read_only=True))

def store_record(kind, record):
    item = [value if isinstance(value, str) else str(value)
            for value in reply_item(kind, record)]
    return reply_record(kind, item)

class StoreReader:
    """Reads a store forward, so that only a part of it is in memory.  A
    ValueError if the sources are not correct"""

    def __init__(self, store, kind, sources, record_filter):
        self.store = store
        self.kind = kind
        self.sources = sources
        self.names = source_names(store, kind, sources)
        self.record_filter = record_filter
        self.position = BEGINNING

    def newest(self, count):
        """The newest "count" records, with no filter"""

        self._advance(self.store.read(self.kind, None, 1))  # before the read
        records = [] if self.names == set() else  \
            self.store.read(self.kind, self.names, count)
        self._advance(records)
        return [store_record(self.kind, record) for record in records]

    def all(self):
        """Each record that agrees with the filter, from its first time"""

        if self.record_filter.since:
            self.position = self.store.position(
                self.kind, self.record_filter.since)
        return self._pages(self.names)

    def later(self):
        """The records after those that were given.  A source can be new, so
        all sources are read"""

        return (record for record in self._pages(None)
                if record.source == "*" or self._is_source(record.source))

    def _is_source(self, source):
        return self.sources == ["*"] or source in self.names or  \
            self.kind == "log" and any(topic_filter_match(name, source)
                                       for name in self.sources)

    def _pages(self, names):
        records = True
        while records:
            records = self.store.read(
                self.kind, names, READ_SIZE, self.position)
            for record in records:
                shown = store_record(self.kind, record)
                if self.record_filter(shown):
                    yield shown
            if not self._advance(records):
                return

    def _advance(self, records):
        positions = [record.position for record in records if record.position]
        if positions:
            self.position = positions[-1]
        return bool(positions)

def list_from_store(store, kinds, sources, output):
    rows = []
    for kind in kinds:
        names = source_names(store, kind, sources)
        rows += [(kind, source, *values)
                 for source, values in sorted(store.list(kind).items())
                 if names is None or source in names]
    output.sources(rows)

def read_from_store(store, kind, sources, count, record_filter, follow,
    output):

    reader = StoreReader(store, kind, sources, record_filter)
    if count == "all":
        output.records(reader.all())
    elif record_filter.is_used():
        output.records(newest(reader.all(), count))
    else:
        output.records(reader.newest(count))
    try:
        while follow:
            time.sleep(FOLLOW_PERIOD)
            output.records(reader.later())
    except KeyboardInterrupt:
        pass

# --------------------------------------------------------------------------- #
# Commands

class RecorderGroup(click.Group):
    """The Recorder runs if there is no sub-command: an option is first, or
    an argument with a "/".  Each other unknown word is an error"""

    def parse_args(self, context, arguments):
        first = arguments[0] if arguments else "-"
        if first != "--help" and (first.startswith("-") or "/" in first):
            arguments = ["run", *arguments]
        return super().parse_args(context, arguments)

@click.group(cls=RecorderGroup)
def main():
    """Record the log records of Services, and show them

    With no sub-command, "run" is used.  "list" and "read" ask the running
    Recorder.  With "--bootstrap", "-b", they read its store directly"""

@main.command(name="run")
@click.option("--lru_cache_size", "-l", type=click.INT,
    default=LRU_CACHE_SIZE, show_default=True, help="Topics held at once")
@click.option("--ring_buffer_size", "-r", type=click.INT,
    default=RING_BUFFER_SIZE, show_default=True,
    help="Log records held for each topic")
@click.option("--store", "store_url", default=STORE_URL, show_default=True,
    metavar="STORAGE_URL", help="Store of the records")
@click.option("--no_store", is_flag=True, help="Keep records in memory only")
@click.option("--reply_limit", type=click.IntRange(1, 65_536),
    default=REPLY_LIMIT, show_default=True, help="Records in one reply")
@click.option("--write_period", type=click.FloatRange(0.1, 60.0),
    default=WRITE_PERIOD, show_default=True,
    help="Seconds between writes to the store")
@click.option("--storage_free", type=click.IntRange(0, 99),
    default=STORAGE_FREE, show_default=True,
    help="Percent of the disk that stays free")
@click.argument("topic_path_filter", required=False,
    default=f"{get_namespace()}/+/+/+/log")

def run_command(lru_cache_size, ring_buffer_size, store_url, no_store,
    reply_limit, write_period, storage_free, topic_path_filter):
    """Run the Recorder (default sub-command)

    \b
    • TOPIC_PATH_FILTER: MQTT topic filter, default NAMESPACE/+/+/+/log
    """

    tags = ["ec=true"]  # TODO: Add ECProducer tag before add to Registrar
    init_args = actor_args(SERVICE_TYPE, None, None, PROTOCOL, tags)
    init_args["topic_path_filter"] = topic_path_filter
    init_args["lru_cache_size"] = lru_cache_size
    init_args["ring_buffer_size"] = ring_buffer_size
    init_args["reply_limit"] = reply_limit
    init_args["write_period"] = write_period
    init_args["storage_free"] = storage_free
    if not no_store:
        try:
            init_args.update(open_store(store_url))
        except ValueError as error:
            raise SystemExit(f"Error: {error}")
    run_recorder(init_args)

def client_options(command):
    """The options of each sub-command that reads records"""

    for option in (
        click.option("--timeout", "-t", type=click.FloatRange(0.1),
            default=TIMEOUT, show_default=True,
            help="Seconds to wait for the complete reply"),
        click.option("--store", "store_url", metavar="STORAGE_URL",
            help=f"With -b, the store to read  [default: {STORE_URL}]"),
        click.option("--bootstrap", "-b", is_flag=True,
            help="Read the store directly, with no Recorder"),
        click.option("--json", "is_json", is_flag=True,
            help="One JSON object on each line, always in UTC"),
        click.option("--utc", is_flag=True,
            help="Date/times in UTC, and not in local time")):
        command = option(command)
    return command

def sources_of(kind, sources, bootstrap, store_url):
    """The sources of a request.  They are examined here, because a Recorder
    gives no reason to its client when it refuses a request"""

    if store_url and not bootstrap:
        raise click.UsageError('"--store" needs "--bootstrap", "-b"')
    sources = list(sources) or ["*"]
    try:
        source_names(None, kind, sources, found={})
    except ValueError as error:
        raise click.UsageError(str(error))
    return sources

def use_store(store_url, function, *arguments):
    """Read the store.  The exit status"""

    try:
        function(open_store_to_read(store_url or STORE_URL), *arguments)
        return 0
    except BrokenPipeError:                    # a function of click
        raise
    except (OSError, ValueError) as error:
        report(f"Error: {error}")
        return 1

@main.command(name="exit")
@click.option("--timeout", "-t", type=click.FloatRange(0.1), default=TIMEOUT,
    show_default=True, help="Seconds to wait for the Recorder")

def exit_command(timeout):
    """Stop the Recorder, after its records are stored"""

    session = Session(timeout)
    session.send("exit")
    raise SystemExit(session.run())

@main.command(name="list")
@click.option("--kind", "-k", type=click.Choice(KINDS),
    help="Kind of record  [default: each kind]")
@client_options
@click.argument("sources", nargs=-1, metavar="[SOURCE ...]")

def list_command(kind, sources, bootstrap, store_url, timeout, utc, is_json):
    """List the sources: number of records, first and last time

    \b
    • SOURCE: Log topic, "+" and "#" can be used.  Default is each source
    """

    kinds = [kind] if kind else list(KINDS)
    sources = sources_of(kinds[0], sources, bootstrap, store_url)
    output = Output(utc=utc, is_json=is_json)
    if bootstrap:
        status = use_store(
            store_url, list_from_store, kinds, sources, output)
    else:
        status = list_from_recorder(kinds, sources, timeout, output)
    raise SystemExit(status)

@main.command(name="read")
@click.option("--count", "-n", type=CountType(), default=10,
    show_default=True, metavar="COUNT",
    help='Newest records that agree with all filters, or "all"')
@click.option("--follow", "-f", is_flag=True,
    help="Continue with new records until Ctrl-C")
@click.option("--kind", "-k", type=click.Choice(KINDS), default="log",
    show_default=True, help="Kind of record")
@click.option("--since", metavar="TIME",
    help='From this arrival time: "15m", "2h", "3d", "09:00" or a date/time')
@click.option("--until", metavar="TIME", help="Up to this arrival time")
@click.option("--level", "-l", type=click.Choice(LEVELS, case_sensitive=False),
    help="This level and the more serious ones")
@click.option("--grep", "-g", type=PatternType(), metavar="PATTERN",
    help="Text that agrees with a regular expression")
@click.option("--ignore_case", "-i", is_flag=True,
    help="Upper and lower case are equal for --grep")
@click.option("--number", is_flag=True, help="Show the number of each record")
@client_options
@click.argument("sources", nargs=-1, metavar="[SOURCE ...]")

def read_command(count, follow, kind, since, until, level, grep, ignore_case,
    number, sources, bootstrap, store_url, timeout, utc, is_json):
    """Show stored records, oldest first

    \b
    • SOURCE: Log topic, "+" and "#" can be used.  Default is each source
    """

    sources = sources_of(kind, sources, bootstrap, store_url)
    if follow and until:
        raise click.UsageError('"--follow" and "--until" cannot be combined')
    if follow and kind != "log" and not bootstrap:
        raise click.UsageError(
            '"--follow" is for the kind "log", unless "--bootstrap" is used')
    since, age = parse_time(since, utc) if since else (None, None)
    until, _ = parse_time(until, utc) if until else (None, None)
    level = level and level.upper()
    is_one = sources != ["*"] and len(sources) == 1 and  \
        not set("+#") & set(sources[0])
    output = Output(utc, number, not is_one, is_json)
    if bootstrap:
        record_filter = RecordFilter(since, until, level, grep, ignore_case)
        status = use_store(store_url, read_from_store, kind, sources, count,
            record_filter, follow, output)
    else:
        duration = "*"
        if age is not None:                    # on the clock of the Recorder
            duration, since = max(1.0, age), None
        elif since:                            # the two clocks can differ
            now = datetime.now(tz=timezone.utc)
            duration = max(1.0, (now - since).total_seconds() + CLOCK_MARGIN)
        record_filter = RecordFilter(since, until, level, grep, ignore_case)
        status = read_from_recorder(kind, sources, count, record_filter,
            duration, follow, timeout, output)
    raise SystemExit(status)

# --------------------------------------------------------------------------- #
# "doctor": Recorder plan, section 4.16

OK, WARNING, FAULT = "OK", "WARNING", "FAULT"
RESULTS = (OK, WARNING, FAULT)       # the exit status is the index

SETTLE_TIME = 0.5                    # seconds, for a second Recorder
TIMES_SHOWN = 5                      # the newest ones

DOCTOR_VARIABLES = ["metrics.not_stored", "storage.state", "storage.url",
                    "storage_free"]

class Doctor:
    """Examines a store and its Recorder, and changes nothing"""

    def __init__(self, directory, quick=False, utc=False):
        self.directory = directory
        self.quick = quick
        self.utc = utc
        self.checks = []             # (AREA, RESULT, TEXT, ADVICE or None)
        self.is_locked = False

    def status(self):
        return max((RESULTS.index(result) for _, result, _, _ in self.checks),
                   default=0)

    def add(self, area, result, text, advice=None):
        self.checks.append((area, result, text, advice))

    def _times(self, entries):
        times = [display_time(at, self.utc)
                 for _, at in entries[-TIMES_SHOWN:]]
        more = "the newest: " if len(entries) > len(times) else ""
        return f"{len(entries)} ({more}{', '.join(times)})"

    def location(self, storage_free):
        """The store, or None if it cannot be read"""

        area = "Location"
        try:
            store = open_store_to_read(f"file:{self.directory}")
            status = os.stat(".")
            self.is_locked = is_store_locked()
            version = store_version()
            usage = shutil.disk_usage(".")
        except ValueError as error:
            self.add(area, FAULT, str(error))
            return None
        except OSError as error:
            self.add(area, FAULT, f"The store cannot be read: {error}",
                f'Examine "{self.directory}", or use "--store"')
            return None
        self.add(area, OK, f"The store is {self.directory}")
        if version not in (None, str(STORE_VERSION)):
            self.add(area, FAULT, f"The store has the version {version}, and "
                f"this program can use version {STORE_VERSION}",
                "Use a later version of Aiko Services")
            return None
        if status.st_uid != os.geteuid():
            self.add(area, WARNING, "A different user owns the store",
                "Run the Recorder and this command as the same user")
        if status.st_mode & 0o077:
            self.add(area, WARNING, "Other users can read or write the store: "
                f"its permissions are {status.st_mode & 0o777:o}",
                f'chmod 700 "{self.directory}"')
        free = 100 * usage.free / usage.total if usage.total else 0
        text = f"{free:.0f}% of the disk is free, and the limit is "  \
               f"{storage_free}%"
        if free < storage_free:
            self.add(area, FAULT, f"{text}: records are not stored",
                "Remove other files, or use a smaller \"--storage_free\"")
        else:
            self.add(area, OK, text)
        return store

    def store(self, store):
        reports = store.check(self.quick)
        if self.is_locked and any(
            report["problems"] for report in reports.values()):
            reports = store.check(self.quick)  # a file closed at that moment
        for kind, report in reports.items():
            self._records(kind, report)
            self._files(kind, report)
            self._stops(kind, report)

    def _records(self, kind, report):
        area = "Records"
        damaged = report["damaged"]
        if report["incomplete"] and self.is_locked:
            damaged -= 1                       # a write that continues
        if report["absent"]:
            self.add(area, FAULT, f"{kind}: {report['absent']} records are "
                "lost", "They cannot be made again.  Examine the disk")
        if damaged:
            self.add(area, WARNING, f"{kind}: {damaged} lines are damaged or "
                "not complete", "One is usual after an abrupt stop.  If there "
                "are more, examine the disk")
        if report["repeated"]:
            self.add(area, WARNING, f"{kind}: {report['repeated']} records "
                "are there two times", "Each one is shown one time")
        if report["unknown"]:
            self.add(area, WARNING, f"{kind}: {report['unknown']} lines are "
                "from a later version", "Use a later version of Aiko Services")
        if not (damaged or any(report[name] for name in
            ("absent", "repeated", "unknown"))):
            part = ", in the files that were read" if self.quick else ""
            self.add(area, OK, f"{kind}: {report['lines']} lines, and none is "
                f"damaged or absent{part}")

    def _files(self, kind, report):
        files, indexes = [], []
        for name, text in report["problems"]:
            if text.startswith("damaged lines") or "not complete" in text:
                continue                       # in "Records"
            made_again = name in ("summary", "changes") or  \
                name.endswith(".index")
            (indexes if made_again else files).append(f"{kind}/{name}: {text}")
        for text in files:
            self.add("Files", WARNING, text,
                'If "Records" shows no loss, no action is necessary')
        if not files:
            self.add("Files", OK, f"{kind}: {report['files']} files, "
                f"{report['size']} bytes")
        for text in indexes:
            self.add("Index", WARNING, text,
                "The Recorder makes it again when it starts")
        if not indexes:
            self.add("Index", OK, f"{kind}: it agrees with the records")

    def _stops(self, kind, report):
        area = "Stops"
        if report["abrupt"]:
            self.add(area, WARNING, f"{kind}: abrupt stops: "
                f"{self._times(report['abrupt'])}", 'Use "aiko_recorder '
                'exit", Ctrl-C or SIGTERM to stop the Recorder')
        if report["clock"]:
            self.add(area, WARNING, f"{kind}: the clock went back: "
                f"{self._times(report['clock'])}", '"--since" and "--until" '
                "can be incorrect near these times")
        if not report["abrupt"] and not report["clock"]:
            self.add(area, OK, f"{kind}: no abrupt stop"
                + ("" if self.quick else ", and the clock did not go back"))

    def recorder(self, found, variables, end):
        """"found" is {TOPIC_PATH: protocol}"""

        area = "Recorder"
        name, _, version = PROTOCOL.rpartition(":")
        correct = [topic_path for topic_path, protocol in found.items()
                   if protocol == PROTOCOL]
        for topic_path, protocol in found.items():
            if protocol != PROTOCOL:
                self.add(area, WARNING, f"{topic_path} has the version "
                    f"{protocol.removeprefix(f'{name}:')}, and not {version}",
                    "Start it again with the same version as this command")
        if not correct:
            reason = "there is no connection to the MQTT server"  \
                if end == "no server" else "no Recorder answers"
            text = "A process has the lock of the store" if self.is_locked  \
                else "No process has the lock of the store"
            self.add(area, WARNING, f"{text}, and {reason}",
                "Examine the MQTT server and the Registrar" if self.is_locked
                or end == "no server" else 'Start it: "aiko_recorder"')
            return
        if len(correct) > 1:
            self.add(area, WARNING, f"{len(correct)} Recorders operate: "
                f"{', '.join(sorted(correct))}", "One is sufficient")
        state = variables.get("storage.state")
        text = f'{correct[0]} operates, and its "storage.state" is "{state}"'
        advice = {
            "fault": "Examine the disk, and the log of the Recorder",
            "stopped": "There is too little free space",
            "none": 'It was started with "--no_store"'}.get(state)
        self.add(area, FAULT if state in ("fault", "stopped") else
            WARNING if state in (None, "none") else OK, text, advice)
        not_stored = variables.get("metrics.not_stored", "0")
        if not_stored != "0":
            self.add(area, WARNING, f"{not_stored} records were not stored "
                "since it started", "They are lost if they are not in memory")
        if len(correct) > 1 or state in (None, "none"):
            return
        host = correct[0].split("/")[1]
        url = variables.get("storage.url", "")
        if host != get_hostname() or not self.is_locked or  \
            os.path.realpath(url.removeprefix("file:")) !=  \
            os.path.realpath(self.directory):
            self.add(area, WARNING, "It uses a different store: "
                f"{url} on {host}", 'Use "--store", or run this command '
                "on that host")

def find_recorders(timeout):
    """({TOPIC_PATH: protocol}, variables of the first one, how it ended)"""

    found, values = {}, {}
    variables = Variables(values)

    def finish_timer():
        event.remove_timer_handler(finish_timer)
        aiko.process.terminate()

    def add_handler(service_details, _):
        topic_path, _, protocol = service_details[:3]
        if not protocol.startswith(f"{PROTOCOL.rpartition(':')[0]}:"):
            return
        found[topic_path] = protocol
        if len(found) == 1:
            variables.request(topic_path, DOCTOR_VARIABLES)
            event.remove_timer_handler(finish_timer)
            event.add_timer_handler(finish_timer, min(timeout, SETTLE_TIME))

    event.add_timer_handler(finish_timer, timeout)
    do_discovery(Recorder, ServiceFilter(), add_handler)
    return found, values, run_event_loop()

@main.command(name="doctor")
@click.option("--quick", is_flag=True,
    help="Do not read each record: the last file and the sizes only")
@click.option("--json", "is_json", is_flag=True, help="One JSON object")
@click.option("--utc", is_flag=True,
    help="Date/times in UTC, and not in local time")
@click.option("--store", "store_url", default=STORE_URL, show_default=True,
    metavar="STORAGE_URL", help="Store to examine")
@click.option("--timeout", "-t", type=click.FloatRange(0.1), default=TIMEOUT,
    show_default=True, help="Seconds to wait for the Recorder")

def doctor_command(quick, is_json, utc, store_url, timeout):
    """Examine the store and the Recorder, and change nothing

    The exit status is 0 if all is OK, 1 for a WARNING and 2 for a FAULT"""

    try:
        directory = store_directory(store_url)
    except ValueError as error:
        raise click.UsageError(str(error))
    found, variables, end = find_recorders(timeout)
    if end == "Ctrl-C":
        raise SystemExit(130)
    doctor = Doctor(directory, quick, utc or is_json)
    try:
        storage_free = int(variables.get("storage_free", STORAGE_FREE))
    except ValueError:
        storage_free = STORAGE_FREE
    store = doctor.location(storage_free)
    if store:
        doctor.store(store)
    doctor.recorder(found, variables, end)
    if is_json:
        names = ("area", "result", "text", "advice")
        click.echo(json.dumps({"result": RESULTS[doctor.status()],
            "checks": [dict(zip(names, check)) for check in doctor.checks]},
            ensure_ascii=False))
    else:
        for area, result, text, advice in doctor.checks:
            click.echo(f"{result:<8} {area:<9} {text}")
            if advice and result != OK:
                click.echo(f"{'':<19}Advice: {advice}")
    raise SystemExit(doctor.status())

if __name__ == "__main__":
    main()

# --------------------------------------------------------------------------- #

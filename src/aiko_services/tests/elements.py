# PipelineElements shared by the Aiko Services tests
# ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
# FrameSource, FrameFilter and FrameSink build a three element Pipeline that
# runs without a broker, without hardware and without a media dependency.
# A PipelineDefinition deploys them from "aiko_services.tests.elements"
#
# The tests read their results from the "RESULTS" dictionary.  A
# PipelineDefinition deploys a PipelineElement by its canonical module name,
# so the tests must import "RESULTS" from this module, and not keep the
# shared state in the test module.  Otherwise, pytest imports the test module
# under a second name and each name gets its own "RESULTS"
#
# Usage
# ~~~~~
#     from aiko_services.tests.elements import RESULTS, do_results_initialize
#
# To Do
# ~~~~~
# - Replace "RESULTS" with a Recorder Service, when the golden trace
#   machinery of the testing strategy (e_06) exists

import threading
from typing import Tuple

import aiko_services as aiko

__all__ = ["FrameFilter", "FrameSink", "FrameSource", "HeadElement",
           "MockDatabase", "RESULTS", "do_results_initialize"]

RESULTS = {}
_run_id = 0

# "run_id":     Identifies the current test run, see "do_results_initialize()"
# "generated":  Frames that FrameSource.frame_generator() offered
# "delivered":  stream.frame_id of every Frame that reached FrameSink
# "stopped":    FrameSink stopped the test
# "watchdog":   FrameSink stopped the test because the watchdog timer fired
# "head":       HeadElement calls ("start_stream", "stop_stream"), the
#               Frames that passed it, and the exception of its thread
# "database":   the texts that MockDatabase applied, and its DROP_FRAMEs

# The Aiko Services Process, its event loop and its mailboxes are one per
# operating system process, but pytest runs every test in that same process.
# Thus the Pipeline of an earlier test can still hold queued Frames.  Each
# PipelineElement keeps the "run_id" of its own test run and ignores the
# Frames of every other run

def do_results_initialize():
    global _run_id
    _run_id += 1
    RESULTS.clear()
    RESULTS.update({"run_id": _run_id,
        "generated": 0, "delivered": [], "stopped": False, "watchdog": False,
        "head": {"calls": [], "frames": 0, "thread_exception": None},
        "database": {"applied": [], "dropped": 0}})
    return RESULTS

do_results_initialize()  # "RESULTS" is complete before any test runs

# --------------------------------------------------------------------------- #
# FrameSource generates Frames on the frame_generator() thread
#
# FrameSource and FrameSink read the port name and the port type from their
# own PipelineDefinition "input" and "output" declarations.  Thus one pair
# of PipelineElements tests any other PipelineElement, e.g "frame" for the
# unit tests, and "images" or "texts" for the media PipelineElements
#
# parameter: "rate" is the frame_generator() frames per second

class FrameSource(aiko.PipelineElement):
    def __init__(self, context):
        context.set_protocol("frame_source:0")
        context.call_init(self, "PipelineElement", context)
        self.run_id = RESULTS["run_id"]

    def start_stream(self, stream, stream_id):
        rate, _ = self.get_parameter("rate", 100.0)
        self.create_frames(stream, self.frame_generator, rate=float(rate))
        return aiko.StreamEvent.OKAY, {}

    def frame_generator(self, stream, frame_id):
        if self.run_id != RESULTS["run_id"]:  # Frames of an earlier test run
            return aiko.StreamEvent.STOP, {"diagnostic": "Test run complete"}
        RESULTS["generated"] += 1
    # This seeds the Frame swag, so it must not be empty.  process_frame()
    # produces the payload of the declared "output" port
        return aiko.StreamEvent.OKAY, {"frame_id": frame_id}

# FrameSource has no "input", so process_frame() has no Frame arguments.
# The Frame payload is "stream.frame_id", which every test asserts upon.
# A port type of "[type]" carries the payload inside a list

    def process_frame(self, stream) -> Tuple[aiko.StreamEvent, dict]:
        port = self.definition.output[0]
        payload = stream.frame_id
        if str(port["type"]).startswith("["):
            payload = [payload]
        return aiko.StreamEvent.OKAY, {port["name"]: payload}

# --------------------------------------------------------------------------- #
# FrameFilter keeps every "keep_every" Frame and returns "stream_event" for
# the other Frames.  This is the "VideoSample" and "TextSample" behavior,
# without their media imports
#
# parameter: "keep_every" of 0 returns "stream_event" for every Frame
# parameter: "stream_event" is a name from "STREAM_EVENTS", e.g "DROP_FRAME"

# P12: a PipelineDefinition parameter is an untrusted name, so this
# dictionary is the allowed list.  Never use getattr() or eval() on it

STREAM_EVENTS = {
    "DROP_FRAME": aiko.StreamEvent.DROP_FRAME,
    "NO_FRAME":   aiko.StreamEvent.NO_FRAME,
    "OKAY":       aiko.StreamEvent.OKAY
}

class FrameFilter(aiko.PipelineElement):
    def __init__(self, context):
        context.set_protocol("frame_filter:0")
        context.call_init(self, "PipelineElement", context)

    def process_frame(self, stream, frame) -> Tuple[aiko.StreamEvent, dict]:
        keep_every, _ = self.get_parameter("keep_every", 1)
        keep_every = int(keep_every)  # PipelineDefinition parameters are raw
        stream_event, _ = self.get_parameter("stream_event", "DROP_FRAME")

        if not keep_every or stream.frame_id % keep_every:
            return STREAM_EVENTS[str(stream_event)], {}
        return aiko.StreamEvent.OKAY, {"frame": frame}

# --------------------------------------------------------------------------- #
# HeadElement is a head PipelineElement with no inputs and no outputs, which
# runs a thread, for example "SendStoreForward" before "(ReadCSVFile ...)".
# Its thread raises an exception and catches it, as such an element must.
# Its process_frame() passes each Frame on with no change

class HeadElement(aiko.PipelineElement):
    def __init__(self, context):
        context.set_protocol("head_element:0")
        context.call_init(self, "PipelineElement", context)
        self.run_id = RESULTS["run_id"]

    def start_stream(self, stream, stream_id):
        RESULTS["head"]["calls"].append("start_stream")
        threading.Thread(target=self._thread, daemon=True).start()
        return aiko.StreamEvent.OKAY, {}

    def _thread(self):
        try:
            raise RuntimeError("HeadElement thread: deliberate exception")
        except RuntimeError as error:
            RESULTS["head"]["thread_exception"] = str(error)

    def process_frame(self, stream) -> Tuple[aiko.StreamEvent, dict]:
        if self.run_id == RESULTS["run_id"]:
            RESULTS["head"]["frames"] += 1
        return aiko.StreamEvent.OKAY, {}

    def stop_stream(self, stream, stream_id):
        RESULTS["head"]["calls"].append("stop_stream")
        return aiko.StreamEvent.OKAY, {}

# --------------------------------------------------------------------------- #
# FrameSink records the Frames that arrive and stops the test.  The test
# stops when "frames_wanted" Frames arrive, or when the watchdog timer fires
#
# The watchdog bounds every test that uses these PipelineElements, so that a
# frame_generator() that stops FAILS the test and does not hang the test suite
#
# parameter: "frames_wanted" Frames that stop the test
# parameter: "watchdog_time" seconds before the watchdog stops the test

class FrameSink(aiko.PipelineElement):
    def __init__(self, context):
        context.set_protocol("frame_sink:0")
        context.call_init(self, "PipelineElement", context)
        self.run_id = RESULTS["run_id"]
        self.stream = None

    def start_stream(self, stream, stream_id):
        self.stream = stream
        watchdog_time, _ = self.get_parameter("watchdog_time", 5.0)
        aiko.add_timer_handler(self._watchdog_handler, float(watchdog_time))
        return aiko.StreamEvent.OKAY, {}

# FrameSink accepts any "input" port name, so "**kwargs" replaces it

    def process_frame(self, stream, **kwargs) -> Tuple[aiko.StreamEvent, dict]:
        if self.run_id != RESULTS["run_id"]:  # Frames of an earlier test run
            return aiko.StreamEvent.OKAY, {}
        RESULTS["delivered"].append(stream.frame_id)
        frames_wanted, _ = self.get_parameter("frames_wanted", 10)
        if len(RESULTS["delivered"]) >= int(frames_wanted):
            self._stop_test()
        return aiko.StreamEvent.OKAY, {}

    def _watchdog_handler(self):
        RESULTS["watchdog"] = True
        self._stop_test()

    def _stop_test(self):
        if self.run_id == RESULTS["run_id"] and not RESULTS["stopped"]:
            RESULTS["stopped"] = True
            aiko.remove_timer_handler(self._watchdog_handler)
        # StreamState.STOP stops the frame_generator() thread.  Otherwise
        # that thread keeps running and changes "RESULTS" for the next test
            if self.stream:
                self.stream.set_state(aiko.StreamState.STOP)
                self.stream = None
            aiko.process.terminate()  # TODO: Improve Aiko Services Process exit

# --------------------------------------------------------------------------- #
# MockDatabase plays a database element between ReadStoreForward and
# CommitStoreForward.  It records each "text" that it applies.  It returns
# StreamEvent.DROP_FRAME for its first "drop_first" Frames, as a database
# element does when it rolls back.  It stops the test when "frames_wanted"
# texts are applied (0: never), or when the watchdog timer fires
#
# parameter: "frames_wanted" applied texts that stop the test (0)
# parameter: "drop_first"    Frames dropped before the first apply (0)
# parameter: "watchdog_time" seconds before the watchdog stops the test

class MockDatabase(aiko.PipelineElement):
    def __init__(self, context):
        context.set_protocol("mock_database:0")
        context.call_init(self, "PipelineElement", context)
        self.run_id = RESULTS["run_id"]
        self.stream = None

    def start_stream(self, stream, stream_id):
        self.stream = stream
        watchdog_time, _ = self.get_parameter("watchdog_time", 10.0)
        aiko.add_timer_handler(self._watchdog_handler, float(watchdog_time))
        return aiko.StreamEvent.OKAY, {}

    def process_frame(self, stream, text) -> Tuple[aiko.StreamEvent, dict]:
        if self.run_id != RESULTS["run_id"]:  # Frames of an earlier test run
            return aiko.StreamEvent.OKAY, {}
        database = RESULTS["database"]
        drop_first, _ = self.get_parameter("drop_first", 0)
        if database["dropped"] < int(drop_first):
            database["dropped"] += 1
            return aiko.StreamEvent.DROP_FRAME, {}
        database["applied"].append(text)
        frames_wanted, _ = self.get_parameter("frames_wanted", 0)
        if int(frames_wanted) and len(database["applied"]) >= int(frames_wanted):
            self._stop_test()
        return aiko.StreamEvent.OKAY, {}

    def _watchdog_handler(self):
        RESULTS["watchdog"] = True
        self._stop_test()

    def _stop_test(self):
        if self.run_id == RESULTS["run_id"] and not RESULTS["stopped"]:
            RESULTS["stopped"] = True
            aiko.remove_timer_handler(self._watchdog_handler)
            if self.stream:
                self.stream.set_state(aiko.StreamState.STOP)
                self.stream = None
            aiko.process.terminate()

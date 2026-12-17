# Usage
# ~~~~~
# pytest [-s] unit/test_stream_drop_frame.py
# pytest [-s] unit/test_stream_drop_frame.py::test_drop_frame_generator_runs
#
# Test methodology: M2 (boundary), see constitution "e_06_TestingStrategy"
#
# Regression test for GitHub Issue #62: "VideoSample pipeline locks up after
# the first frame".  A PipelineElement that returns StreamEvent.DROP_FRAME
# set StreamState.DROP_FRAME on the Stream that the Pipeline thread and the
# frame_generator() thread share.  The frame_generator() thread looped only
# while the state was StreamState.RUN.  Thus the first dropped Frame stopped
# that thread.  The Pipeline then generated no more Frames, made no
# diagnostic and waited for the Stream Lease to expire
#
# StreamState.DROP_FRAME and StreamState.NO_FRAME describe one Frame, not
# the Stream.  Two Pipeline behaviors follow, and both are tested here:
# - The frame_generator() thread keeps running through both states
# - Both states revert to StreamState.RUN when the Frame is complete
#
# Note: The graph position of the PipelineElement is important.  A later
# PipelineElement that returns StreamEvent.OKAY also sets the state back to
# StreamState.RUN, and hides the defect.  Thus the tests put the
# PipelineElement that drops Frames last in the graph as well
#
# Each test asserts a negative fact (ADR-014): the frame_generator() did NOT
# stop.  A watchdog timer bounds every test.  Thus a regression FAILS the
# test and does not hang the test suite
#
# To Do
# ~~~~~
# - Test StreamEvent.DROP_FRAME returned by start_stream() and stop_stream()
# - Test StreamEvent.DROP_FRAME returned by a remote PipelineElement
# - Consolidate the overlap with "test_stream_event.py" and
#   "test_stream_lock.py", which their own To Do lists request

from aiko_services.tests.elements import RESULTS, do_results_initialize
from aiko_services.tests.unit import do_create_pipeline

FRAME_RATE = 100.0    # Hz: frame_generator() Frames per second
FRAMES_WANTED = 10    # Frames that must reach FrameSink to stop the test
WATCHDOG_TIME = 5.0   # seconds: a stopped frame_generator() fails the test
WATCHDOG_DROP = 1.0   # seconds: when every Frame is dropped, nothing arrives

GRAPH_FILTER_MIDDLE = "(FrameSource FrameFilter FrameSink)"
GRAPH_FILTER_LAST = "(FrameSource FrameSink FrameFilter)"

PIPELINE_DEFINITION = """{
  "version": 0, "name": "p_test", "runtime": "python",
  "graph": ["__GRAPH__"],
  "elements": [
    { "name":   "FrameSource",
      "input":  [],
      "output": [{"name": "frame", "type": "int"}],
      "parameters": {"rate": __FRAME_RATE__},
      "deploy": {"local": {"module": "aiko_services.tests.elements"}}
    },
    { "name":   "FrameFilter",
      "input":  [{"name": "frame", "type": "int"}],
      "output": [{"name": "frame", "type": "int"}],
      "parameters": {"keep_every": __KEEP_EVERY__,
                     "stream_event": "__STREAM_EVENT__"},
      "deploy": {"local": {"module": "aiko_services.tests.elements"}}
    },
    { "name":   "FrameSink",
      "input":  [{"name": "frame", "type": "int"}],
      "output": [],
      "parameters": {"frames_wanted":  __FRAMES_WANTED__,
                     "watchdog_time":  __WATCHDOG_TIME__},
      "deploy": {"local": {"module": "aiko_services.tests.elements"}}
    }
  ]
}
"""

def do_run_pipeline(keep_every,
    stream_event="DROP_FRAME", graph=GRAPH_FILTER_MIDDLE,
    watchdog_time=WATCHDOG_TIME):

    do_results_initialize()

    pipeline_definition = PIPELINE_DEFINITION  \
        .replace("__GRAPH__",         graph)  \
        .replace("__FRAME_RATE__",    str(FRAME_RATE))  \
        .replace("__KEEP_EVERY__",    str(keep_every))  \
        .replace("__STREAM_EVENT__",  stream_event)  \
        .replace("__FRAMES_WANTED__", str(FRAMES_WANTED))  \
        .replace("__WATCHDOG_TIME__", str(watchdog_time))

    do_create_pipeline(pipeline_definition, stream_id="1", frame_data=None)
    return RESULTS

def do_assert_generator_ran(results, frames_wanted=FRAMES_WANTED):
    assert not results["watchdog"],  \
        f'frame_generator() stopped after {results["generated"]} frames: '  \
        f'the watchdog stopped the test with '  \
        f'{len(results["delivered"])} frames delivered'
    assert results["generated"] > 2  # negative fact: it did not stop at 2
# The Pipeline can deliver one more Frame, which its mailbox already holds
# when FrameSink stops the test
    assert len(results["delivered"]) >= frames_wanted

# --------------------------------------------------------------------------- #
# The frame_generator() must not stop when a PipelineElement drops a Frame.
# Before the fix, "generated" stopped at 2 Frames and the Pipeline waited
# for the Stream Lease to expire

def test_drop_frame_generator_runs():
    do_assert_generator_ran(do_run_pipeline(keep_every=2))

# StreamEvent.DROP_FRAME returned by the LAST PipelineElement in the graph.
# No later PipelineElement returns StreamEvent.OKAY, so nothing else sets
# the Stream state back to StreamState.RUN

def test_drop_frame_last_element_generator_runs():
    do_assert_generator_ran(
        do_run_pipeline(keep_every=2, graph=GRAPH_FILTER_LAST))

# StreamEvent.NO_FRAME sets the other transient StreamState.  Unlike
# StreamEvent.DROP_FRAME, it does not stop the Pipeline graph, so only the
# LAST PipelineElement in the graph shows this defect

def test_no_frame_last_element_generator_runs():
    do_assert_generator_ran(do_run_pipeline(
        keep_every=2, stream_event="NO_FRAME", graph=GRAPH_FILTER_LAST))

# A PipelineElement that drops EVERY Frame is a "frame sink".  No Frame
# reaches FrameSink, so only the watchdog stops the test.  The
# frame_generator() must keep running for all of that time

def test_drop_every_frame_generator_runs():
    results = do_run_pipeline(keep_every=0, watchdog_time=WATCHDOG_DROP)

    assert results["watchdog"]         # nothing arrives, so nothing stops it
    assert results["delivered"] == []  # negative fact: nothing gets through
    assert results["generated"] > FRAMES_WANTED,  \
        f'frame_generator() stopped after {results["generated"]} frames, '  \
         'when every frame was dropped'

# Dropped Frames must not change "stream.frame_id" of the Frames that the
# Pipeline keeps.  Every PipelineElement that samples depends on this

def test_drop_frame_keeps_expected_frame_ids():
    results = do_run_pipeline(keep_every=3)
    do_assert_generator_ran(results)

    delivered = results["delivered"]
    assert [frame_id for frame_id in delivered if frame_id % 3] == []
    assert delivered == sorted(delivered)
    assert len(set(delivered)) == len(delivered)  # no duplicated Frames

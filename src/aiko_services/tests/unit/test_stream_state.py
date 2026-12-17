# Usage
# ~~~~~
# pytest [-s] unit/test_stream_state.py
# pytest [-s] unit/test_stream_state.py::test_stream_state_transient_or_final
#
# Test methodology: M3 (foundational primitive), see constitution
# "e_06_TestingStrategy"
#
# The StreamEvent to StreamState mapping is the contract that the Pipeline
# frame_generator() thread and the Pipeline frame processing thread share.
# Both threads read "Stream.state", so the vocabulary must stay exact:
#
# - StreamState.RUN, NO_FRAME and DROP_FRAME are the "working" states.  The
#   frame_generator() thread continues while the Stream is in one of them
# - StreamState.NO_FRAME and DROP_FRAME are transient.  They describe one
#   Frame, so they revert to StreamState.RUN when that Frame is complete
# - StreamState.ERROR and STOP are final.  They stop the frame_generator()
#
# GitHub Issue #62 was a break of the first rule and the second rule, see
# "test_stream_drop_frame.py".  "Stream.set_state()" keeps the third rule:
# a later state does not replace ERROR or STOP, except that ERROR replaces
# STOP

from aiko_services.main.pipeline import _STREAM_STATE_WORKING
from aiko_services.main.stream import (
    Stream, StreamEvent, StreamEventName, StreamState, StreamStateName
)
from aiko_services.tests.unit import do_compose_pipeline

PIPELINE_DEFINITION = """{
  "version": 0, "name": "p_test", "runtime": "python",
  "graph": ["(FrameSource)"],
  "elements": [
    { "name":   "FrameSource",
      "input":  [],
      "output": [{"name": "frame", "type": "int"}],
      "deploy": {"local": {"module": "aiko_services.tests.elements"}}
    }
  ]
}
"""

TRANSIENT_STATES = [StreamState.DROP_FRAME, StreamState.NO_FRAME]
FINAL_STATES = [StreamState.ERROR, StreamState.STOP]

# --------------------------------------------------------------------------- #
# The "working" states are exactly RUN and the transient states.  A final
# state must never be a "working" state, because the frame_generator()
# thread continues while the Stream is in a "working" state

def test_stream_state_transient_or_final():
    assert StreamState.RUN in _STREAM_STATE_WORKING
    for stream_state in TRANSIENT_STATES:
        assert stream_state in _STREAM_STATE_WORKING
    for stream_state in FINAL_STATES:  # negative fact
        assert stream_state not in _STREAM_STATE_WORKING
    assert len(_STREAM_STATE_WORKING) == len(TRANSIENT_STATES) + 1

# Every StreamEvent and every StreamState has exactly one name.  The
# Pipeline diagnostics use these names, so a new event or state without a
# name is a silent diagnostic

def test_stream_event_and_state_names():
    for name, value in vars(StreamEvent).items():
        if not name.startswith("_"):
            assert value in StreamEventName
    for name, value in vars(StreamState).items():
        if not name.startswith("_"):
            assert value in StreamStateName

# "PipelineImpl._process_stream_event()" maps what a PipelineElement returns
# onto the Stream state.  StreamEvent.OKAY must map to StreamState.RUN, and
# the transient events must map to their own transient states
#
# StreamEvent.STOP and StreamEvent.ERROR destroy the Stream, so they are
# tested by "test_stream_event.py" with a running Pipeline

def test_process_stream_event_maps_transient_events():
    pipeline = do_compose_pipeline(PIPELINE_DEFINITION)
    stream = Stream()

    expected = {
        StreamEvent.OKAY:       StreamState.RUN,
        StreamEvent.NO_FRAME:   StreamState.NO_FRAME,
        StreamEvent.DROP_FRAME: StreamState.DROP_FRAME
    }
    for stream_event, stream_state in expected.items():
        assert pipeline._process_stream_event(
            "FrameSource", stream, stream_event, {}) == stream_state

# --------------------------------------------------------------------------- #
# "Stream.set_state()": StreamState.ERROR and STOP are final.  Before the
# fix, its "if / if-else" chain assigned every state except STOP, so RUN
# replaced ERROR and STOP.  Then a frame_generator() thread that set RUN
# restarted a Stream that another thread had stopped

ALL_STATES = [StreamState.RUN, StreamState.NO_FRAME, StreamState.DROP_FRAME,
              StreamState.STOP, StreamState.ERROR, StreamState.USER]

def test_set_state_working_states_change():
    stream = Stream()
    for stream_state in [StreamState.NO_FRAME, StreamState.DROP_FRAME,
                         StreamState.RUN, StreamState.USER, StreamState.RUN]:
        stream.set_state(stream_state)
        assert stream.state == stream_state

def test_set_state_error_is_final():
    for stream_state in ALL_STATES:
        stream = Stream()
        stream.set_state(StreamState.ERROR)
        stream.set_state(stream_state)
        assert stream.state == StreamState.ERROR  # negative fact: no change

def test_set_state_stop_is_final_except_error():
    for stream_state in ALL_STATES:
        stream = Stream()
        stream.set_state(StreamState.STOP)
        stream.set_state(stream_state)
        if stream_state == StreamState.ERROR:
            assert stream.state == StreamState.ERROR
        else:
            assert stream.state == StreamState.STOP  # negative fact

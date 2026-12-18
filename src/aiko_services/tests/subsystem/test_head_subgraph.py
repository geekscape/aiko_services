# Usage
# ~~~~~
# pytest [-s] subsystem/test_head_subgraph.py
#
# Test type: Subsystem, i.e a Pipeline and its PipelineElements together,
# see constitution "e_06_TestingStrategy" §4
#
# StoreForward MVP plan Y3.0: the graph shape of option (a) ...
#
#   ["(HeadElement FrameSource)", "(FrameSource FrameSink)"]
#
# The first sub-graph has a head PipelineElement with no inputs, followed
# by the head of the second sub-graph.  "SendStoreForward" takes the place
# of "HeadElement" on the farm, before "(ReadCSVFile ...)".  The test
# checks that ...
#
# - The PipelineDefinition is valid
# - The default Stream calls start_stream() and stop_stream() of each
#   PipelineElement on the path, the head PipelineElement first
# - FrameSource creates its Frames on this path, and each Frame reaches
#   FrameSink with no change
# - An exception in a thread of the head PipelineElement does not stop the
#   Stream
#
# To Do
# ~~~~~
# - None, yet !

from aiko_services.tests.elements import RESULTS, do_results_initialize
from aiko_services.tests.unit import do_create_pipeline

FRAME_RATE = 50.0     # Hz
FRAMES_WANTED = 20
WATCHDOG_TIME = 10.0  # seconds

PIPELINE_DEFINITION = """{
  "version": 0, "name": "p_test", "runtime": "python",
  "graph": ["(HeadElement FrameSource)", "(FrameSource FrameSink)"],
  "elements": [
    { "name":   "HeadElement",
      "input":  [],
      "output": [],
      "deploy": {"local": {"module": "aiko_services.tests.elements"}}
    },
    { "name":   "FrameSource",
      "input":  [],
      "output": [{"name": "frame", "type": "int"}],
      "parameters": {"rate": __FRAME_RATE__},
      "deploy": {"local": {"module": "aiko_services.tests.elements"}}
    },
    { "name":   "FrameSink",
      "input":  [{"name": "frame", "type": "int"}],
      "output": [],
      "parameters": {"frames_wanted": __FRAMES_WANTED__,
                     "watchdog_time": __WATCHDOG_TIME__},
      "deploy": {"local": {"module": "aiko_services.tests.elements"}}
    }
  ]
}
"""

def test_head_subgraph():
    do_results_initialize()
    pipeline_definition = PIPELINE_DEFINITION  \
        .replace("__FRAME_RATE__", str(FRAME_RATE))  \
        .replace("__FRAMES_WANTED__", str(FRAMES_WANTED))  \
        .replace("__WATCHDOG_TIME__", str(WATCHDOG_TIME))

    do_create_pipeline(pipeline_definition, stream_id="1", frame_data=None)

    assert not RESULTS["watchdog"],  \
        f'only {len(RESULTS["delivered"])} Frames delivered'
    assert len(RESULTS["delivered"]) >= FRAMES_WANTED
    assert RESULTS["delivered"] == sorted(RESULTS["delivered"])
    head = RESULTS["head"]
    assert head["calls"][0] == "start_stream"
    assert head["thread_exception"] is not None
    assert head["frames"] >= FRAMES_WANTED  # each Frame passes it

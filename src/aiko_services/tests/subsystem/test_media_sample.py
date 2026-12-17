# Usage
# ~~~~~
# pytest [-s] subsystem/test_media_sample.py
# pytest [-s] subsystem/test_media_sample.py::test_video_sample_keeps_frames
#
# Test type: Subsystem, i.e a Pipeline and the PipelineElement library
# together, see constitution "e_06_TestingStrategy" §4
#
# "VideoSample" and "TextSample" are the PipelineElements of GitHub Issue
# #62: "VideoSample pipeline locks up after the first frame".  Both return
# StreamEvent.DROP_FRAME for the Frames that they do not keep
#
# "test_stream_drop_frame.py" tests the Pipeline behavior with a
# PipelineElement that the tests own.  These tests use the shipped media
# PipelineElements, and a Pipeline graph of the same shape as Issue #62,
# without a camera, a display or a video file
#
# Note: The media PipelineElement package needs "opencv-python", which the
# core dependencies of "pyproject.toml" do not include.  Line 114 of
# "video_io.py" reads "cv2.CAP_AVFOUNDATION" outside of the guarded import,
# so "import aiko_services.elements.media" fails without OpenCV.  These
# tests skip when OpenCV is absent
#
# To Do
# ~~~~~
# - Add "AudioSample", "ImageResize" and the other media PipelineElements
# - Test "sample_rate" of 0, after GitHub PR #63 lands.  Note that
#   "TextSample" needs the same divide-by-zero fix as "VideoSample"

import pytest

pytest.importorskip("cv2",
    reason='"aiko_services.elements.media" needs the "opencv-python" package')

from aiko_services.tests.elements import RESULTS, do_results_initialize
from aiko_services.tests.unit import do_create_pipeline

FRAME_RATE = 100.0    # Hz: frame_generator() Frames per second
FRAMES_WANTED = 10    # Frames that must reach FrameSink to stop the test
WATCHDOG_TIME = 5.0   # seconds: a stopped frame_generator() fails the test

PIPELINE_DEFINITION = """{
  "version": 0, "name": "p_test", "runtime": "python",
  "graph": ["__GRAPH__"],
  "elements": [
    { "name":   "FrameSource",
      "input":  [],
      "output": [{"name": "__PORT__", "type": "__PORT_TYPE__"}],
      "parameters": {"rate": __FRAME_RATE__},
      "deploy": {"local": {"module": "aiko_services.tests.elements"}}
    },
    { "name":   "__SAMPLE_ELEMENT__",
      "input":  [{"name": "__PORT__", "type": "__PORT_TYPE__"}],
      "output": [{"name": "__PORT__", "type": "__PORT_TYPE__"}],
      "parameters": {"sample_rate": __SAMPLE_RATE__},
      "deploy": {"local": {"module": "__SAMPLE_MODULE__"}}
    },
    { "name":   "FrameSink",
      "input":  [{"name": "__PORT__", "type": "__PORT_TYPE__"}],
      "output": [],
      "parameters": {"frames_wanted": __FRAMES_WANTED__,
                     "watchdog_time": __WATCHDOG_TIME__},
      "deploy": {"local": {"module": "aiko_services.tests.elements"}}
    }
  ]
}
"""

VIDEO_SAMPLE = ("VideoSample", "aiko_services.elements.media.video_io",
                "images", "[image]")
TEXT_SAMPLE = ("TextSample", "aiko_services.elements.media.text_io",
               "texts", "[str]")

def do_run_pipeline(sample_element, sample_rate, sample_last=False):
    element_name, module, port, port_type = sample_element
    graph = f"(FrameSource {element_name} FrameSink)"
    if sample_last:
        graph = f"(FrameSource FrameSink {element_name})"

    do_results_initialize()

    pipeline_definition = PIPELINE_DEFINITION  \
        .replace("__GRAPH__",           graph)  \
        .replace("__SAMPLE_ELEMENT__",  element_name)  \
        .replace("__SAMPLE_MODULE__",   module)  \
        .replace("__PORT_TYPE__",       port_type)  \
        .replace("__PORT__",            port)  \
        .replace("__FRAME_RATE__",      str(FRAME_RATE))  \
        .replace("__SAMPLE_RATE__",     str(sample_rate))  \
        .replace("__FRAMES_WANTED__",   str(FRAMES_WANTED))  \
        .replace("__WATCHDOG_TIME__",   str(WATCHDOG_TIME))

    do_create_pipeline(pipeline_definition, stream_id="1", frame_data=None)
    return RESULTS

def do_assert_sampled(results, sample_rate):
    assert not results["watchdog"],  \
        f'frame_generator() stopped after {results["generated"]} frames: '  \
        f'the watchdog stopped the test with '  \
        f'{len(results["delivered"])} frames delivered'
    assert results["generated"] > 2  # negative fact: it did not stop at 2

    delivered = results["delivered"]
    assert len(delivered) >= FRAMES_WANTED
    assert [frame_id for frame_id in delivered
            if frame_id % sample_rate] == []  # keeps every Nth Frame only
    assert delivered == sorted(delivered)
    assert len(set(delivered)) == len(delivered)  # no duplicated Frames

# --------------------------------------------------------------------------- #
# The Pipeline graph of GitHub Issue #62 is
# "(VideoReadWebcam VideoSample VideoShow)".  FrameSource replaces the
# camera and FrameSink replaces the display

def test_video_sample_keeps_frames():
    do_assert_sampled(do_run_pipeline(VIDEO_SAMPLE, sample_rate=3), 3)

# "VideoSample" as the last PipelineElement of the graph.  No later
# PipelineElement returns StreamEvent.OKAY to set the Stream state back

def test_video_sample_last_element_keeps_frames():
    results = do_run_pipeline(VIDEO_SAMPLE, sample_rate=3, sample_last=True)

    assert not results["watchdog"],  \
        f'frame_generator() stopped after {results["generated"]} frames'
    assert results["generated"] > 2
    assert len(results["delivered"]) >= FRAMES_WANTED  # FrameSink is first

# "TextSample" is the same behavior in a different media PipelineElement,
# so the Pipeline fix must not be specific to one PipelineElement

def test_text_sample_keeps_frames():
    do_assert_sampled(do_run_pipeline(TEXT_SAMPLE, sample_rate=2), 2)

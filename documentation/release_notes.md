---
title: Aiko Services release notes
description: Release notes for each Aiko Services version — GitHub full
  changelog link, features, testing and bug fixes — most recent release
  first
type: release-notes
audience: [developers, end-users]
status: operational
ste: false
version: "0.8-dev"
last_updated: 2026-12-30
---

# Aiko Services release notes

One section per release, most recent first.  Each release provides the
GitHub full changelog link and summarizes the noteworthy features, testing
and bug fixes.

**Language rule (adopted 2026-07-31).** Write each new release section in
ASD-STE100 Simplified Technical English, at the `adapted` level of
the project STE profile [Privately maintained].
This rule applies to v0.8 and to each release after it. The v0.6
(human-written) and v0.7 (A.I-written) sections stay unchanged, because
they are a historical record. Thus the front-matter `ste:` field of this
document stays `false`: the document as a whole is not STE, but its new
sections are.

---

## Release Notes v0.8 (unreleased, in development)

**Full Changelog**: https://github.com/geekscape/aiko_services/compare/v0.7...v0.8

### Features

* Display Actor, *src/aiko_services/actors/display*, the first package of
  the actors tier (in the wheel): an SSD1306 128x64 OLED as an Actor with
  the protocol *display:0*.  The protocol is the composite of the *Canvas*,
  *Screen* and *Interaction* aspects.  The Actor shows the status of a
  headless host (IP address, connection state, time, load, the last log
  lines).  It accepts the same S-expressions as the aiko_engine_mp OLED,
  for example *(oled:text 0 0 hello)*.  Its settings are shared state that
  the Dashboard edits.  The *aiko_display* command runs the Actor or sends
  it one command, and *aiko_display keys* is an interactive console.  A
  Dashboard plug-in page mirrors the panel live, in Unicode or in ASCII,
  and drives it with the same keys.  The key map is on the Actor.  Applets
  run on the display: games, a forklift, pencil drawings, a clock face,
  animated eyes and a demo tour.  Without the panel, a desktop window, the
  terminal or a PNG file emulates it.  See
  *documentation/actors/display/ReadMe.md*: the Actor, the protocol, the
  Dashboard page, the design record and a step-by-step test guide

* A *(key NAME down)* holds a key for 2 s at most.  A client that holds a
  key sends *down* again.  The Dashboard page and the emulator window do
  this

* Simple example, *src/aiko_services/examples/oled/oled_actor.py*: one
  small Actor that draws on an SSD1306.  It accepts *clear*, *log* and
  *text* of the *display:0* protocol, so the *aiko_display* command and
  the Dashboard page drive it

* Proposal for e_03 task T6, *documentation/actors/display/parameters_streams_shape.md*:
  Parameters and Streams as aspects of an Actor, with the Display Actor as
  the pilot.  No code change

* Classes may now omit the *__init__()* method entirely when they need no
  constructor arguments beyond *context* and no explicit super-class
  initialization: the composition engine synthesizes the cooperative
  constructor, and an optional *PROTOCOL* class attribute replaces
  *context.set_protocol(...)*.  An explicit *__init__()* always takes
  precedence, so all existing code is unaffected

    ```python
    class AlohaHonua(aiko.Actor):    # no __init__() required
        PROTOCOL = "aloha_honua:0"

        def aloha(self, name):
            self.logger.info(f"Aloha {name} !")
    ```

* Eventual-consistency shared state now follows the standard Interface /
  Implementation composition style: *ECProducer* and *ECConsumer* are
  Interfaces implemented by *ECProducerImpl* and *ECConsumerImpl*, with
  new *ec_producer_args()* and *ec_consumer_args()* factories.
  Alternative implementations can now be substituted per composition,
  for example when testing

* New *ECCache*: a general local replica of the shared variables of any
  remote Service.  *ECCache* keeps one leased, filtered *ECConsumer*
  subscription for each Service that matches a *ServiceFilter*.  Each
  subscription feeds a local cache, which gives a synchronous,
  non-blocking *get()* and optional filtered "variable updated"
  call-backs (for example, water marks).  Thus a remote getter becomes a
  local read.  *ECCache* makes the *ServicesCache* pattern of the
  Dashboard available to each Service.  To construct one, use
  *compose_instance(ECCacheImpl, ec_cache_args(service, service_filter))*

* New *elements/cameras* package: machine-vision cameras as DataSources,
  one DataScheme per camera SDK.  Thus a PipelineDefinition selects the
  camera by its DataSource element and *data_sources* URL alone.
  *VideoReadDepthAI* (*elements/cameras/depthai_io.py*) reads Luxonis OAK
  cameras through the DepthAI v3 SDK.  *VideoReadGigE*
  (*elements/cameras/gigev_io.py*) reads GenICam GigE Vision cameras
  through IDS peak, or through Aravis as an experimental backend.  Both
  accept *resolution* (default *1920x1080*, or *native*) and
  *frame_rate* (default *8.0* until higher rates are proven, or a
  fraction such as *25/1*).  Both
  publish *state*, *frames*, *measured_fps*, *last_error* and the
  camera's own *sensor.\** values to the dashboard.  The GigE camera adds
  *backend*, *trigger*, *exposure_us* and *gain*.  Its *exposure_us* and
  *gain* are writable on the dashboard while the camera runs.  Every
  module imports without its SDK and reports a diagnostic when the scheme
  is used.  New *ImageDewarp* (*elements/cameras/image_dewarp.py*)
  undistorts each image with an OpenCV calibration read from
  *calibration_path*.  Three example PipelineDefinitions use placeholder
  URLs that discover the first camera

* StoreForward, *src/aiko_services/main/store_forward*: the
  *SegmentStoreForward* Actor, one for each host, moves segments (files:
  video segments, images, tensors) between two hosts across a link that
  is not reliable.  It takes custody of each file that is put in its
  outbox.  It sends the file to the inbox of the peer, verifies it with
  sha256 and continues after an interruption.  The *server* role has the
  HTTP routes.  The *edge* role is always the client and needs no inbound
  port.  The state (*link*, *queue.\**, *metrics.\**) is shared, thus the
  Dashboard shows it.  The command is *aiko_store_forward server | edge*.
  The protocol is *store_forward:0*.  The *store_forward://* DataScheme
  and the *VideoWriteStoreForward* DataTarget put video segments from a
  Pipeline in the outbox.  See *documentation/concepts/store_forward.md*

* StoreForward generic elements and text segments,
  *src/aiko_services/elements/media/store_forward_base.py*:
  *WriteStoreForward* writes frames as segments named
  *<writer>_<UTC>_<sequence>* into an outbox.  *ReadStoreForward* reads
  them from the inbox of the peer, one segment at a time, in the order
  that each writer wrote them.  It holds a missing sequence for
  *gap_timeout* seconds.  *CommitStoreForward* moves a segment to *done/*
  only after the elements before it returned *OKAY*.  Delivery is thus
  at-least-once.  A media type supplies a *SegmentCodec*.  The first is
  *TextCodec*, with *TextWriteStoreForward* and *TextReadStoreForward*:
  a header line with the frame fields, then the text, optionally gzip.
  The *store_forward://* DataScheme is now also a source.  See
  *documentation/elements/media/store_forward_base.md*

* *aiko_store_forward* no longer needs an MQTT server to start.  It
  stores and forwards without one, and tries MQTT again in the
  background.  New option *--queue_alert_s* (default 3600) sets the share
  item *queue.alert* and logs a warning while the oldest outbox segment
  is older than that

* *VideoWriteStoreForward* defaults are now *format* *avc1* (H.264 in
  MP4) and *frame_rate* *8.0*.  Measured on an embedded ARM computer,
  OpenCV's *mp4v* takes 111 ms per 1920x1080 frame and *avc1* 35 ms.
  The Pipeline holds the Stream lock while a frame is encoded, so the
  source is not read meanwhile.  A slow encode thus loses frames at the
  source.  *store_forward_pipeline_0.json* and the cameras' recording
  examples *depthai_pipeline_2.json* and *gigev_pipeline_1.json* encode
  *avc1*

* Camera DataSources gain *focus_assist*: when true, *sensor.sharpness*
  on the dashboard gives the Laplacian variance of the gray center third
  of a frame, once a second.  Turn a manual focus ring until it peaks.
  *VideoReadGigE* gains *max_exposure_us*, the auto-expose ceiling.  Its
  default is 80 % of the frame period when free-running, 100 ms at 8 fps.
  The old fixed 250 ms ceiling slowed a camera in a dim scene below its
  *frame_rate*

* *VideoReadGigE* uses a camera's own image features when it has them.
  *exposure_us* *auto* is now the camera's continuous auto exposure and
  gain.  *max_exposure_us* caps it, and *frame_rate* is held.  *host* is
  the one-shot auto-expose.  It now skips the frames that a free-running
  camera had queued.  New *brightness_target* and *white_balance*.  In
  *crop* mode the camera delivers the target size itself when that keeps
  90 % of the view.  On an embedded ARM computer at 1920x1080 this took
  the IDS camera from 7.0 to 8.00 fps, with neutral color.  The camera's
  *sensor.auto_status*, *sensor.white_balance*, *sensor.temperature_c*
  and *sensor.packets_dropped* are on the dashboard

* The camera DataSources capture on a thread of their own and queue two
  frames.  *frame_generator()* only takes a ready frame, so the Stream
  lock is free while the camera waits.  Before, a camera's wait held
  that lock for most of each frame period.  The event loop then never
  reached its MQTT messages, so a dashboard showed no variables for the
  Pipeline.  New share key *frames_dropped*

* New *elements/web* package.  *VideoShowWeb*
  (*elements/web/web_io.py*) is a pass-through element that shows the
  latest image in a browser as a live MJPEG stream.  The page also shows
  the shared state of chosen elements, aiming overlays and a
  *focus_assist* switch.  It costs nothing while nobody watches.  One
  browser at 4 fps cost 8 % of one core on an embedded ARM computer.
  Example *web_pipeline_0.json*

* New DataSchemes *depthai* (*elements/cameras/scheme_depthai.py*) and
  *gigev* (*elements/cameras/scheme_gigev.py*), on the shared
  *DataSchemeCamera* base (*elements/cameras/scheme_camera.py*).  A
  capture failure returns *StreamEvent.STOP*, so the Stream ends on the
  main event thread.  Each capture is bounded by a timeout, so the
  Stream can always be destroyed.  The camera SDKs are the new optional
  dependencies *depthai* and *ids_peak* (Linux only) in *pyproject.toml*

* New PipelineElements.  *SyntheticVideoRead* (*elements/media/
  synthetic_io.py*) is a DataSource that synthesizes video frames without
  a camera.  Each frame shows the *frame_id* as large text and a UTC
  timestamp below it.  Thus a person can check the frame order and the
  frame rate by eye, or in a recording.  *CaptureLimit* (*elements/
  control/elements.py*) stops a Stream when a bound is reached.  The
  bounds are *frame_count* Frames, *duration* seconds of wall-clock time
  (a unit suffix is accepted, for example *10m*), *run_time* seconds of
  media time, and an S-expression *condition* that becomes false.  The
  first bound that fires wins.  It is medium-neutral: the bounding Frame passes through with
  *StreamEvent.STOP*, and later queued Frames are dropped.  Two example
  PipelineDefinitions, *synthetic_pipeline_0.json* (display) and
  *synthetic_pipeline_1.json* (record to MP4), run without hardware.  The
  *control* package now has an *__init__.py*

* New DataScheme *synth* (*elements/media/scheme_synth.py*).  The URL
  grammar is *synth://kind/pattern?option=value*, parsed with
  *urllib.parse*, so more kinds and patterns can follow.  *(synth://)*
  selects *video/plain* at 1920x1080 with the frame id and the timestamp
  in white on black.  The options are *width*, *height*, *text*, *color*
  and *background*.  The renderer uses Pillow only, so OpenCV is not
  needed.  This scheme is about data provenance and is unrelated to the
  *Mock* placeholder PipelineElement in *elements/media/elements.py*

* The Registrar Interface now declares its public API — *service_add()*,
  *service_remove()*, *services_share()* and *services_history()* — as
  real, documented methods that *RegistrarImpl* implements.  The wire
  commands *(add ...)*, *(remove ...)*, *(share ...)* and *(history ...)*
  are unchanged.  They now parse and delegate onto those methods.  The
  Recorder Interface likewise declares *recorder_handler()*

* Public API docstrings: the new and updated Interfaces (*ECProducer*,
  *ECConsumer*, *ECCache*, *Registrar*, *Recorder*, *Hooks*) document
  each method's contract, arguments, wire form and reply convention

* Every concepts document (*documentation/concepts/*) now links directly
  to its source code file at the top of its Overview section

* Aiko Services adopts **ASD-STE100 Simplified Technical English** (STE)
  for its documentation and technical communications.  STE is a controlled
  language: a limited vocabulary, one meaning for each word, short
  sentences, the active voice and no semicolons.  The documentation becomes
  easier to read for a person whose first language is not English.  It also
  becomes easier for a language model to translate.  Each OKF document
  declares its level in the new *ste:* front-matter field, which is *full*,
  *adapted* or *false*.  A declaration is earned: a document changes from
  *false* only when its text complies.  These release notes follow the same
  rules from v0.8 onward, and so do the commit messages

* New *documentation/tools/*: three command-line tools that verify and
  prepare a document for STE.  *asd_ste100_lint.py* is the gate, and it
  reports seven counts: long sentences, prose semicolons, British spelling,
  swap-list words, Latin abbreviations, contractions and sentence shape.  A
  document is converted when all seven read zero.  *asd_ste100_fix.py*
  applies the mechanical corrections only, and *asd_ste100_semisplit.py*
  divides the prose semicolons into sentences.  All of *documentation/* is
  now converted: 183 documents declare *ste: adapted*, and the five
  historical records keep *ste: false* on purpose

* Daemon supervision, *src/aiko_services/main/daemon_supervisor*
  (ADR-026): the operating system starts one daemon for each host, the
  ProcessManager, and its definition file starts everything else.
  *aiko_supervisor render* shows the service description and changes
  nothing.  *aiko_supervisor install* writes a systemd unit on Linux or a
  launchd agent on macOS.  Then *start*, *stop*, *status* and *uninstall*

* ProcessManager definition files: each entry starts with an *enabled*
  flag, *true* or *false*.  An entry can also be an object with *enabled*,
  *command* and *cwd*, which starts the process in that working
  directory.  *aiko_process create* gains *--cwd*

* FunctionGate, *src/aiko_services/main/function_gate.py*: one aspect,
  composed into every Actor, decides which functions the message bus may
  call (P12, ADR-023).  An Implementation gives it an allow list, usually
  *interface_functions()* of its Interfaces.  The default allows every
  function, as before

* *aiko_process run* is safe by default: from the message bus it accepts
  only *(list ...)* and *(set_log_level ...)*.  *--unsafe* accepts every
  function of the ProcessManager Interface.  The shared state holds the
  process table, one *process.UID* entry for each process

* WhisPlay Actor, *src/aiko_services/actors/whisplay*: the camera on the
  240x280 color panel of a WhisPlay HAT, and a long button press, more
  than 3 s, that starts an action.  The default action halts the
  Raspberry Pi cleanly.  The command is *aiko_whisplay*

* *ec_item_name()* makes the name of a shared item from its keys.  A key can
  thus have a full stop, for example a topic path with a long host name

* *aiko.process.message_counts* counts the messages that a process received,
  handled and ignored.  The Recorder shows the counts as metrics

* The Recorder works and has tests: the *aiko_recorder* command, filters,
  dispatch that denies by default, and each record published as it
  arrived

* The Aiko Dashboard moves to *src/aiko_services/ide/tui/dashboard*.  It
  gains pages for the ProcessManager, the Recorder, a Category and the
  HyperSpace.  A ProcessManager definition can be held in a Category

* New tutorial *documentation/tutorials/production_instance.md*: a 24x7
  instance on Linux, with one ProcessManager that systemd starts

* StoreForward link connection, *main/store_forward/link_connection_mqtt.py*:
  one MQTT client for one StoreForward link to a remote MQTT server,
  separate from the MQTT connection of the process (P13, ADR-030).  QoS 1,
  a clean session, its own thread and a bounded queue.  The link reconnects
  with back-off and jitter, resolves the host name at each connect, and
  makes its subscriptions again at each connect.  Each accepted message
  gets one callback: confirmed (PUBACK) or not confirmed.  Its state is a
  second *Connection* instance, *link.LINK_ID*, with the existing states
  *NONE* and *TRANSPORT*, and a reason (*tcp*, *timeout*, *refused_N*,
  *subscribe*, *disconnected*, *stopped*).  The URL is
  *mqtt://USER@HOST:PORT/?password_file=PATH*

* StoreForward sender, *main/store_forward/store_forward_sender.py*: the
  send logic of the SegmentStoreForward Actor (outbox scan, states, retry,
  back-off, *.sent/*, *sent_max_age*, *queue.alert*) is now the class
  *StoreForwardSender*.  The Actor and the *SendStoreForward* element use
  it.  New options: *retry_backoff_max* (the upper limit of the back-off,
  default 3600 s), *store_state* (*both*, the default, or *producer*) and
  *ordered* (default true).  With *producer* and *ordered*, the outbox
  goes in name order, one segment at a time, and a failed segment blocks
  the next ones

* StoreForward over MQTT, the sending end,
  *main/store_forward/store_forward_mqtt.py*.
  *StoreForwardMessageMQTTClient* publishes each segment as one QoS 1
  message on its own link connection.  On the same connection, it
  receives the answer *(acknowledge PROTOCOL ID SHA256 okay)* or
  *(acknowledge PROTOCOL ID SHA256 fail REASON)*.
  A confirmed publish gives *offered*.  No answer before *grace_time*
  gives *failed_timeout* and a resend.  *StoreForwardMessageNull* is the
  same client over an in-process link, *link_connection_null.py*, for
  tests.  A message larger than *max_payload* (default 1,900,000 B) is
  not sent: it gives *failed_size* and moves to *.rejected/* under the
  outbox, and the next segment goes.  The server mosquitto 2.1 closes a connection
  that sends a packet larger than its default *max_packet_size*,
  2,000,000 B.  *documentation/design/store_forward/large_segments_mqtt.md*
  gives the configuration for segments up to 10 MB.  New events: *failed_link*, *failed_protocol*,
  *failed_size*, *failed_decode*, *failed_busy*, *failed_answer*

* *SendStoreForward* PipelineElement,
  *elements/media/store_forward_send.py*: sends an outbox from inside a
  Pipeline, with no SegmentStoreForward Actor.  It is the head of a first
  sub-graph, for example *["(SendStoreForward ReadCSVFile)",
  "(ReadCSVFile TextWriteStoreForward CommitCSVOffsets)"]*.  Its thread
  runs a *StoreForwardSender* with the *mqtt*, *null* or *http*
  transport.  It logs each exception and never stops the Stream.  See
  *documentation/elements/media/store_forward_send.md*

* StoreForward over MQTT, the receiving end.  *StoreForwardLinkReceiver*
  (*main/store_forward/store_forward_mqtt.py*) subscribes to the segment
  topic, checks PROTOCOL, NAME, SIZE and SHA256, and answers each failure
  at once.  *ReadStoreForward* with *store_state: producer* takes each
  segment from the link in memory, with *data_sources*
  *(store_forward://LINK_ID)* and *link_url*.  It answers *okay* when
  *CommitStoreForward* has every frame of the segment.  A segment that is
  not committed within *commit_timeout* (default 60 s), for example after
  a *DROP_FRAME*, gets *fail timeout*.  A different segment while one is
  in flight gets *fail busy*.  *SegmentCodec.read_bytes()* decodes a
  segment in memory, and *TextCodec* implements it.  See
  *documentation/elements/media/store_forward_base.md*

### Deprecations and compatibility

The wire protocol is unchanged, except the StoreForward answer (the
first item below).  For Python code:
* **The *aiko_registrar* command needs the sub-command *run***.  With no
  sub-command, it shows its help and does not start the Registrar.
  *aiko_recorder* is the same.  Change *"true aiko_registrar"* to *"true
  aiko_registrar run"* in each ProcessManager definition file, script and
  *systemd* unit **before** you update a host

* **Breaking (StoreForward HTTP):** the answer of the server Actor is
  now *okay*, not *ok*, and *acknowledge()* accepts only *okay*.  The
  MQTT transport uses the same word.  Upgrade the two ends of a link
  together.  An answer that is not accepted only causes a resend


* **Deprecated (still working in v0.8, removed in the next release):**
  positional construction of eventual-consistency state, for example
  *ECProducer(service, share)* and *ECConsumer(service, id, cache,
  topic_control, filter)*.  Migrate to the composed form:
  *compose_instance(ECProducerImpl, ec_producer_args(service, share))*

* **Breaking:** subclassing *ECProducer* or *ECConsumer* directly — they
  are now abstract Interfaces.  Subclass *ECProducerImpl* /
  *ECConsumerImpl* instead

* **Breaking (unlikely):** the *Registrar* and *Recorder* Interfaces now
  declare abstract methods.  Thus a custom subclass must implement those
  methods or compose the supplied Impl.  The former private
  *_service_add()* / *_service_remove()* methods of the Registrar are
  renamed to the public *service_add()* / *service_remove()*

* The republished *(add ...)* payload of the Registrar is now canonical
  *generate()* output, not a byte-for-byte echo of the payload of the
  client.  The two forms are identical for a conforming S-expression
  parser

* Identity checks *type(x) is ECProducer* are no longer true, because the
  instances are composed Implementations.  Use *isinstance(x,
  ECProducer)*

* *pytest* is no longer a dependency of the package.  Install the new
  *test* extra for the tests: *pip install -e ".[test]"*.  The new
  *server* extra installs *flask* for the StoreForward *server* role.  The
  new *video* extra installs *opencv-python* for the video and image
  elements.  The project version is now *0.8.dev0*, the PEP 440 form of
  *\_\_version\_\_* *0.8-dev*

* **Breaking:** function name aliases are dropped (ADR-025, amended
  2026-10-23).  The Display Actor denies *(oled:text ...)*, the other
  *oled:* names, and *(exit)*.  A client of the aiko_engine_mp vocabulary
  must send the plain names.  *WIRE_COMMANDS* becomes *FUNCTIONS*, and
  *metrics.rejected* becomes *metrics.denied*

* **Breaking:** *aiko_process run* denies *(create ...)*, *(destroy ...)*,
  *(exit ...)* and *(stop)* from the message bus.  Give *--unsafe* to
  accept them

* **Breaking:** a ProcessManager definition entry without its *enabled*
  flag is reported and skipped

* **Breaking:** the Dashboard modules move from *aiko_services.main.dashboard*
  to *aiko_services.ide.tui.dashboard*.  A plug-in outside the repository
  that imports *aiko_services.main.dashboard* raises *ImportError*.
  *aiko.ServiceFrame* and *aiko.LogUI* still resolve.  The default
  plug-in module is *aiko_services.ide.tui.dashboard.plugins*

* Log records on the MQTT bus have UTC times, for example
  *2026-12-28T17:35:22.897123+00:00*.  Before, they had local time with no
  zone.  The console and the Dashboard show local time with its zone, and
  *aiko_dashboard --utc* shows UTC.  A program that reads the time at the
  start of a log record must read the new form

* *parse()* is about 2 times faster for a usual message, and 6 times for a
  message of 64 KB.  Its results are the same.  *generate()* gives a length
  to text that starts with a quote, for example *3:'q'*.  Before, *parse()*
  removed those quotes.  An older receiver reads the new form correctly

* A repeated log record that has *%* arguments shows its *Repeated message
  count*.  Before, that line was lost and Python printed a *TypeError*

### Testing

* Unit test baseline raised from 5 to 25 tests.  All of them run without
  an MQTT broker.  New *test_component.py* pins the contract of the
  composition engine (unimplemented-Interface errors, override
  precedence, global-registry filtering, *call_init()* idempotency and
  the synthesized *__init__()*).  New *test_share.py* covers composed EC
  construction, the deprecated-form shim and *ECCache*.  New
  *test_registrar.py* covers the promoted Registrar API and wire
  delegation

* Unit test baseline raised from 97 to 140 tests.  New *test_camera.py*
  pins the camera helpers and proves that the cameras package imports
  with no camera SDK and no OpenCV.  New *test_scheme_depthai.py* and
  *test_scheme_gigev.py* drive the two camera schemes with a fake camera
  (*fake_camera.py*): the URL forms, the parameter coercion, the
  diagnostics, the warm-up, the timeout and stop paths and the writable
  keys.  New *test_depthai_io.py* and *test_gigev_io.py* run an
  in-process Pipeline with that fake.  New *test_image_dewarp.py* shows
  that an identity calibration is a pass-through.  New
  *test_cameras_pipeline_definitions.py* parses the three example
  PipelineDefinitions and resolves each deployed class.  Two new
  integration tests need a camera and an environment variable,
  *AIKO_TEST_DEPTHAI* or *AIKO_TEST_GIGEV*, and skip otherwise

* New *test_scheme_synth.py* pins the pure *render_text_frame()* and
  *parse_synth_url()* helpers and the option validation.  New
  *test_capture_limit.py* runs a three element Pipeline
  (*SyntheticVideoRead*, *CaptureLimit* and an in-process image sink)
  without a broker, once for each of the four bounds.
  *do_create_pipeline()* now accepts *stream_id*, *frame_data* and
  *parameters*, so a test can start a frame generator without a first
  Frame.  The new *do_compose_pipeline()* returns the Pipeline without
  running it.
  These tests skip when OpenCV is absent, because *video_io.py* needs
  *cv2* at import time

* New *test_display.py*, *test_display_cli.py*, *test_display_applets.py*
  and *test_display_dashboard_plugin.py*: 142 tests for the Display Actor.
  They cover graphics, the composed outputs, dispatch and validation, the
  settings and the mirror.  They also cover the command line, the applets
  at three canvas sizes and the Dashboard page.  A pseudo-terminal test
  runs the page for 4 terminal types, 3 locales and 2 sizes.  The 6
  *vt100* cases are expected failures, because asciimatics cannot start
  there.  A fake output stands in for the panel, so no broker and no panel
  are needed.  New *test_example_oled.py*: 4 tests for the simple example

* New *tests/unit/conftest.py*: after each unit test, an autouse fixture
  removes the event-loop timers and mailboxes that the test registered.
  Before, a full unit run left about 490 mailboxes and 70 timers
  registered, and every event-loop pass visited them all.  A timing test
  then failed in each full run on a Raspberry Pi 4 and passed alone.  The
  run is also 8 % faster on macOS.  *AIKO_TEST_REPORT_LEAKS=1* lists the
  tests that leave registrations behind

* New *test_stream_drop_frame.py* is the regression test of GitHub
  Issue #62.  Each of its tests asserts that the frame generator did not
  stop.  A watchdog timer bounds each test, so a regression fails the
  test and does not stop the test suite.  New *test_stream_state.py*
  covers the StreamEvent to StreamState mapping and the transient-or-final
  classification of the states

* New *src/aiko_services/tests/subsystem/* directory for the test type
  that the testing strategy calls "Pipeline and elements together".  Its
  *test_media_sample.py* runs the *VideoSample* and *TextSample*
  PipelineElements in a Pipeline of the same shape as GitHub Issue #62.
  That Pipeline needs no camera, no display and no video file.  These
  tests skip when the *opencv-python* package is absent, because
  *aiko_services.elements.media* does not import without it

* New *src/aiko_services/tests/elements.py* supplies the *FrameSource*,
  *FrameFilter* and *FrameSink* PipelineElements that the unit tests and
  the subsystem tests share.  *FrameSource* and *FrameSink* read their
  port name and port type from their own PipelineDefinition.  Thus one
  pair of PipelineElements tests any other PipelineElement

* New *integration/test_link_connection_mqtt.py* tests the StoreForward
  link connection with mosquitto, through the network chaos monkey: server
  down at the start (*hardfail*), server unreachable at the start
  (*blackhole*) and while connected, connections dropped during publishes
  (*drop_midstream*), server restart, password refused, publish while
  disconnected, a full queue and a host name that does not resolve

* New StoreForward sender tests: *unit/test_store_forward_null.py* (the
  null transport: answers, failures, late answers, order, link faults),
  *integration/test_store_forward_mqtt.py* (mosquitto, through the
  network chaos monkey, a 4.3 MB segment) and
  *subsystem/test_send_store_forward.py* (*SendStoreForward* at the head
  of a Pipeline).  *subsystem/test_head_subgraph.py* tests a head
  sub-graph that refers to the head of the next sub-graph

* New tests of the receiving end: *unit/test_store_forward_link_reader.py*
  (the null transport: okay, *DROP_FRAME*, decode, copy, busy, a lost
  answer, the receiver checks), *subsystem/test_read_store_forward_link.py*
  (a real Pipeline with the new *MockDatabase* test element) and
  *integration/test_store_forward_mqtt_link.py* (the two ends over
  mosquitto: order, a 10 MB CSV segment, a link fault, a server restart)

* New *tests/chaos/store_forward_http_gate.py*: an edge and a server
  SegmentStoreForward Actor over HTTP with large files, a transfer rate
  phase, and a soak with link, server and edge faults.  It runs any
  Aiko Services source tree, so that it compares two versions

* New *integration/test_mqtt_fault_hypotheses.py* tests the fault
  hypotheses C1, C2, C5, C6 and C9 of *main/message/mqtt.py*.  Each real
  fault has a strict *xfail* test.  The results are in
  *documentation/design/store_forward/mqtt_connection_fault_check.md*

### Bug Fixes

* Security: an Actor that is not registered subscribed to the topic
  *None/in*, so each MQTT client could call its functions.  A message could
  remove entries from the Storage of HyperSpace.  Such an Actor now
  subscribes to nothing

* When an *ECProducer* handler refused the value of a client, consumers kept
  the refused value.  They now get the correction last

* *EventList.reset()* keeps the timer list in time order.  Before, it
  restarted each timer from now but did not sort the list again, and
  *loop()* checks only the first timer.  Thus a timer behind a timer
  with a longer period waited for that timer, once, when *loop()*
  started.  A StoreForward outbox scan waited 60 s in a test

* *Stream.set_state()* keeps *StreamState.ERROR* and *StreamState.STOP*
  as final states.  Before, its *if / if-else* chain assigned each state
  except *STOP*, so *RUN* replaced *ERROR* and *STOP*.  Thus a
  frame-generator thread that set *RUN* restarted a Stream that another
  thread had stopped.  Now a later state does not replace them, except
  that *ERROR* replaces *STOP*.  New tests in *test_stream_state.py*

* A PipelineElement that returns *StreamEvent.DROP_FRAME* or
  *StreamEvent.NO_FRAME* no longer stops the Stream.  These two
  StreamStates describe one Frame, but the frame-generator thread and
  the Pipeline thread read the same *Stream.state*.  Thus the first
  dropped Frame stopped the frame-generator thread.  The Pipeline then
  made no more Frames and no diagnostic, and it waited for the Stream
  Lease to expire.  This stopped each Pipeline that samples frames, for
  example *VideoSample* and *TextSample* (GitHub Issue #62)

* A Registrar now probes a primary that the retained bootstrap topic
  announces, before it becomes a secondary.  A retained *(primary found
  ...)* can outlive its Registrar after a power cycle, because the MQTT
  server keeps the retained message but never sends the will.  When the
  probe gets no reply in 3 s, the Registrar publishes *(primary absent)*
  and becomes the primary, in about 5 s.  Before, every new Registrar
  stayed secondary, and the stale announcement had to be cleared by hand.
  *ServicesCache* also logs one WARNING when the Registrar does not reply
  in 5 s.  New tests: 11 unit tests, and
  *tests/integration/test_registrar_election.py*, which needs an MQTT
  server

* Hook state is now per-component.  *HooksImpl* previously kept its hooks
  in a class-level dictionary that every Service in the process shared.
  Thus a hook added on one component was added to all.  Code that relied on
  attaching handlers to another component's hooks will now raise
  *RuntimeError* — attach handlers on the component that declared the
  hook

* Context defaults are no longer shared between Services.  Previously,
  *add_tags()* on one Service (for example, the automatic *ec=true* tag)
  changed the module-level default tags list.  This changed each context
  created after it

* *component.py:_check_interfaces_implemented()* no longer misclassifies
  a seed class without concrete methods as an unimplemented Interface
  (the seed class is the consumer of the Interface contracts, never one
  of them)

* *VideoReader* now reads the caps width and height with the new
  *caps_size()* helper, which supports gst-python 1.26.  In that release
  *Caps.get_structure()* returns a context manager.  Thus the previous
  direct *get_value()* call failed on the first frame of each GStreamer
  reader, for example *VideoReadRTSP*, with *AttributeError:
  'StructureWrapper' object has no attribute 'get_value'*

* The MQTT client connects to the IP address of the MQTT server that
  answered, IPv4 first.  A host name can resolve to an IPv6 address that
  is not routable (on macOS, a *.local* name of a Linux SBC), and paho
  tried each address for 5 s.  The discovery of the command line then
  timed out at random.  Each probe now has a 2 s limit, and paho gets the
  address when TLS is off over TCP.  TLS and websockets keep the name.
  New *get_mqtt_host_address()*.  *get_mqtt_configuration()* gives the
  address as element 7.  New tests: *test_configuration.py* and
  *test_mqtt.py*

* *event.loop()* now limits the work of each pass.  Each mailbox, which
  includes the priority mailbox, handles 16 items at most per pass.  The
  event queue handles 64 items at most per pass.  Before, a mailbox that
  was filled again as fast as it was emptied stopped all other work: the
  timers (thus the Leases), the MQTT messages and the other mailboxes.  A
  priority mailbox item is still handled before the next item of each
  other mailbox.  The timers now use *time.monotonic()* for each check.
  Each timer that is due fires once per pass.  The loop does not sleep
  when work is pending.  A timer handler that removes its timer no longer
  delays the next timer by one period.  New tests: *test_event.py*

* An ECProducer now encodes each incremental *update* and *remove* with
  *generate()*, as the *sync* of the full share does.  Before, an f-string
  made the S-expression.  Thus a value with a space, a parenthesis, a list
  or an empty string arrived damaged or was ignored at each ECConsumer
  and Dashboard.  The *(share ...)* request of an ECConsumer now also uses
  *generate()*, thus a filter that is a list arrives as a list.  New tests
  in *test_share.py*

* *do_command()* and *do_request()* now accept *timeout* (seconds) and
  *timeout_handler*.  Without *timeout*, the environment variable
  *AIKO_DISCOVERY_TIMEOUT* gives the value.  Without either, they wait
  until a Service is discovered, as before.  The *do_request()* timeout
  includes the wait for the response.  When the time expires, the
  *timeout_handler* is called, or a diagnostic is printed.  With
  *terminate=True*, the process then terminates with exit status 1.  Thus
  a command line tool does not wait forever for a Service that is not
  there.  *event.remove_timer_handler()* now changes the handler count
  only when it removes a timer.  Before, *do_command()* removed its timer
  two times, and an event loop could stop while handlers remained.  New
  tests: *test_discovery.py*

* A process with *mqtt_connection_required=False* now connects to the MQTT
  server when the server becomes available.  Before, when the MQTT server
  was not available at start, the process stayed isolated (*Castaway*)
  until it stopped.  Now paho tries the first connection again in the
  background, each 1 s to 30 s.  It tries *AIKO_MQTT_HOST*, else
  *localhost*: when no MQTT server answers,
  *get_mqtt_host_address()* now gives this host, not *None*.  After a
  disconnection, paho connects
  again, as before.  Thus the ProcessManager can start before the MQTT
  server that it starts.  With *mqtt_connection_required=True* (the
  default), a process still stops when the MQTT server is not available
  at start

* While the MQTT client is disconnected, *publish()* now drops the message
  (QoS 0) at once.  Before, each *publish()* waited for 2 s, thus the
  event loop stopped during an MQTT server restart.  *publish()* still
  waits for the first connection after *connect()*, for 2 s at most

* The MQTT client now ignores a refused connection (for example, a bad
  user name or password).  It logs an error and is not *connected*.
  Before, a refused connection was set as *connected*

* *set_last_will_and_testament()* now sends DISCONNECT before it stops the
  paho loop, in the order that paho specifies.  Before, it stopped the
  loop first and waited for a disconnection that did not occur: about
  0.9 s on the event loop thread.  Now it takes 2 ms.  A subscription
  to *#* is also restored after a disconnection.  New tests: in
  *test_mqtt.py*, and *tests/integration/test_mqtt_reconnect.py*, which
  starts and stops its own *mosquitto*

* The ProcessManager's *list* reply is built with *generate()*.  An
  example of the problem is the *-L 8080:127.0.0.1:8080* argument of an
  ssh tunnel.  Before, the client read an argument that starts with digits
  and a colon as a length prefix.  The client's *parse()* then failed with a *TypeError*,
  and *aiko_process list* timed out.  *parse()* now raises *ValueError* for
  a malformed payload: a length prefix longer than the payload, or a list
  without its closing parenthesis.  *do_request()* logs and drops a
  response that does not parse.  New *test_parser.py*

* *ServicesIterator* gains *__iter__()*.  Before, *aiko_registrar list*
  raised on Python 3.13, which refuses a list comprehension over an
  iterator without it.  *Services.copy()* is now a snapshot, with its
  count

* The Dashboard identifies the selected Service by its full topic path.
  Before, it read the display column, which abbreviates a topic path
  longer than 26 characters.  Thus a Service of a remote broker could not
  be selected

* The MQTT client logs the probed and connected address at DEBUG, not
  INFO.  Before, each command-line client printed two lines before its
  own output

---

## Release Notes v0.7

**Full Changelog**: https://github.com/geekscape/aiko_services/compare/v0.6...v0.7

### Features

* Introduced HyperSpace: hyperlinked distributed Services, providing
  Categories (Services that refer to other Services) and Dependencies,
  backed by file-system Storage persistence (*StorageFileImpl*).
  Includes the *aiko_hyperspace* CLI with distributed sub-commands
  *initialize*, *add*, *create*, *destroy*, *list [--recursive]*, *remove*
  and *update* ... plus the *aiko_storage_file* CLI for direct Storage
  commands.  See *src/aiko_services/examples/hyperspace/ReadMe.md*

* Significantly improved ProcessManager, which is now an Actor with a
  distributed CLI to create, list and destroy processes ... and can run
  a ProcessDefinition file.  Multiple ProcessManagers, typically on
  different hosts, are referred to by *name* (defaults to the `hostname`)

* Added Hooks (*main/hook.py*), an extensible mechanism enabling custom
  framework extensions, with initial Actor (message invocation) and
  Pipeline (process frame) hooks.  Hook handlers now receive the
  PipelineElement instance (PR#44)

* Improved Component Interface initialization via new
  *context.call_init(self, "InterfaceName", context, ...)*, which ensures
  that Interface based super-classes are only initialized once.
  All *elements/*, *examples/*, *main/* and *tests/* code updated

* Pipeline improvements ...

    * New *aiko_pipeline list* and *aiko_pipeline update* CLI commands.
      Update an existing Pipeline: create Streams and Frames, set
      parameters and change Pipeline / PipelineElement log levels
      on-the-fly, e.g *--log_level debug_all*
    * Pipeline Graphs now support multiple Graph Paths, selected via
      *create_stream(..., graph_path=...)* or per-frame
      *create_frame(..., graph_path=...)*.  Note: minor API break for
      *PipelineImpl.create_pipeline()*, which adds the *graph_path* argument
    * PipelineDefinition global parameters *_create_stream_* (automatically
      create a Stream) and *_destroy_stream_exit_* (terminate the Pipeline
      when the given Stream is destroyed)
    * Implemented *StreamEvent.DROP_FRAME*, skipping the remaining
      PipelineElements and continuing with the next Frame ... for both
      local and remote (distributed) Pipelines
    * Experimental distributed Streams sliding window protocol, enabled
      via *aiko_pipeline create --windows*
    * Frame generators may return a list of *frame_data* to create multiple
      Frames at once ... and Frame creation self-throttles when the
      Pipeline message mailbox is busy
    * Added memory usage metrics for the process, Frames and
      PipelineElements
    * PipelineDefinition may specify *log_level* for the Pipeline or
      specific PipelineElements
    * Note: *aiko_pipeline create --stream_parameters* (-sp) has been
      replaced by *--parameters* (-p)

* Refactored DataScheme framework out of *elements/media/common_io\*.py*
  into *main/scheme.py* and *main/source_target.py* ... **may affect
  third-party DataSource and DataTarget imports**.  DataSchemes are now
  modular plug-ins, currently *file://*, *tty://* (console text input /
  output), *zmq://* (out-of-band media transfer that avoids loading the
  MQTT server) and *rtsp://* (RTSP video cameras)

* New PipelineElements: ControlFlow *Loop* (*elements/control/*),
  *Expression* for evaluating S-Expressions over Frame data, e.g
  conditionals and defining / deleting / renaming *process_frame()*
  arguments (*elements/utilities/*), *Inspect* and *Metrics* promoted from
  *examples/* into *elements/observe/*, *Mock* and *NoOp* ... plus media
  elements *ImageOverlayFilter*, *ImageSquareCenterCrop*, *VideoReadRTSP*
  and *VideoWriteFiles* (fixed duration video clips stored in
  "yyyy/mm/dd/hh" directory paths)

* Improved Message Transport robustness with *ConnectionState* and
  *MessageState* updates for the MQTT server Connection, so that Services,
  Actors and Pipelines can more robustly manage sending and retrying
  remote function invocations.  Diagnose via *AIKO_LOG_LEVEL_PROCESS=DEBUG*

* Improved Service Discovery with consistent *do_discovery()*,
  *do_command()* and *do_request()* methods, used throughout ... see the
  *examples/aloha_honua/aloha_honua_[123].py* remote function call examples

* Improved Dashboard with a Services list Filter (press "f"), which can
  selectively show Service protocol types and reduces clutter for
  Processes hosting multiple Services ... plus pop-up dialogues when the
  MQTT server and/or Aiko Services Registrar can't be found

* MQTT logging now "rolls-up" duplicate log messages into a single
  "Repeated message count: N", controlled by *AIKO_LOG_REPEAT_PERIOD*
  (default 6 seconds)

* Registrar now shares *aiko.id* as an EventualConsistency variable, an
  aid to determining which Aiko Services "git commit" each Service uses

* New and improved examples: virtual robot simulating a 3D world using the
  Panda3D physics engine with an attached Machine Learning Pipeline,
  XGO-Mini 2 robot integration, YOLOE "Real-Time Seeing Anything",
  Google Colab support (web browser webcam images, audio,
  Speech-To-Text and Text-To-Speech) and *examples/system_pipelines/*
  combining a main Pipeline with a remote YOLOE detection Pipeline

* Added *documentation/concepts/*, one concept document per file covering
  the entire Aiko Services framework (runtime foundations, composition,
  messaging, Services, Pipelines, tools and utilities) ... and
  *documentation/elements/*, covering the PipelineElement library

### Testing

* Aiko Services now supports Python 3.9.7 through to 3.14.2
  (see *pyproject.toml*)

* Added GitHub Actions Continuous Integration, which runs Python *flake8*
  lint checks for critical syntax and runtime-related issues

* Added unit tests for Hooks, Pipeline Graphs and the Stream lock ...
  plus *tests/chaos/network_chaos_monkey.py* for seriously testing
  distributed systems failures (MQTT server, system and application
  Services)

### Bug Fixes

* Fixed Stream *state* race conditions and *stream.lock* acquire / release
  problems in *create_stream()*, *destroy_stream()*, frame generation and
  frame processing (PR#42, PR#45) ... locks are now correctly released
  under all circumstances, including *StreamEvent.ERROR*

* Fixed *stream_id* handling to always be a string type, which fixes
  "stream not found" warnings and a memory leak where completed
  *stream.frames* were not released

* Fixed distributed Pipeline robustness: remote *create_stream()* and
  *process_frame()* invocations are postponed until the remote Pipeline
  has been discovered and is ready ... and remote Pipeline discovery no
  longer creates superfluous remote proxy PipelineElement instances

* Fixed GStreamer *video_reader.py* memory leak caused by an unmanaged
  duplicate buffer ... and prevented the GStreamer C code from overwriting
  Python *image* contents by copying the image buffer

* Fixed *utilities/parser.py* S-Expression parsing of the empty string,
  generation of the empty string ... and Canonical S-Expression tokens
  (*length:data*) containing new-line characters, which avoids unexpected
  token truncation

* Fixed webcam capture on macOS 26 (Tahoe), which now requires OpenCV
  *cv2.CAP_AVFOUNDATION* and an integer camera index

* Fixed Dashboard problems: switching to the Log page or a custom Service
  page for the first time immediately switched back ... and filtering
  Service types caused the selected Service to reference the wrong Service

* Fixed Registrar to correctly remove a Service when the Service is
  removed but its Process is still running ... and to reset
  *service_count* when the MQTT server restarts

* Fixed *utc_iso8601.py* to replace deprecated *datetime.utcnow()* ... and
  replaced all *time.time()* usage with *time.monotonic()* for measuring
  elapsed time

* Fixed PipelineDefinition file parsing ResourceWarning by using a file
  open context manager (PR#47) ... and Pipeline frame generator rate
  timing now sleeps for the correct difference between the expected start
  time and the current time (PR#29)

* Fixed *pyproject.toml* so that *pip install -e .* no longer hangs due to
  large media files in *src/aiko_services/examples/*

---

## Release Notes v0.6

**Full Changelog**: https://github.com/geekscape/aiko_services/compare/v0.5...v0.6

### Features

* Updated Python package dependency version numbers in *pyproject.toml*

* Significant improvements for media primitives such as text, images, video
  and web cameras.  Now supports various different types of *media URL scheme*
  via DataSource and DataTarget, which are PipelineElements that are at
  head or tail of a Pipeline.  The overall naming and implementation details
  are now more consistent.
  For example, use of *aiko.StreamEvent.(OKAY|STOP|ERROR)*

* Refactored Streams and Frames dictionary to a more robust approach using
  Python dataclasses.  Now supports multiple concurrent Frames and per-Stream
  variable.

* Significant improvements for YOLO and face detection examples.
  Also introduced an Aruco Marker detector

* Added PipelineElement *PE_Inspect*, which writes selected *output* values
  to either the terminal console, log or a file

* Improved PipelineElement loading to provide proper diagnostic messages
  should there be a problem

* Improved Pipeline robustness to handle various PipelineElement exceptions
  during calls to start_stream(), frame_generator(), process_frame() and
  stop_stream()

* Pipeline output is determined by the output of the tail (last)
  PipelineElement.  This also allows Pipeline output be either returned
  to a specified queue ... or to a calling parent Pipeline ... or to the
  Pipeline's standard output MQTT topic path

* S-Expressions now support both single-quoted and double-quoted strings

* S-Expressions now serialize and deserialize *None* and *0:*, which fixed
  a problem with the PE_Metrics PipelineElement

* Improved stack trace information for easier debugging for exceptions raised
  by Actor:Message.invoke()

* ActorImpl._post_message() now supports a *delay* parameter for invoking
  methods in the future.  Initially used to wait until remote Pipeline
  lifecycle state is ready, before invoking remote Pipeline.create_stream()

* By default, AIKO_LOG_MQTT environment variable is *all*, meaning that logging
  is sent to both the console and MQTT

### Testing

* Aiko Services *main/* and *elements/media/* code testing using Python 3.13.0

* Some *examples/* only work with Python 3.12.7, due to third-party
  dependencies not being updated and released for 3.13.0

    * Python package *opencv-python* works on Python 3.13.0
    * Python package *langchain*, Ollama and Llama 3.1 LLM works on Python 3.13.0
    * Python package *deepface* works on with Python 3.12.7, but not 3.13.0
    * Python package *torch* works on with Python 3.12.7, but not 3.13.0
    * Ultralytics YOLOv8 example works on Python 3.12.7, but not 3.13.0

### Bug Fixes

* Fixed issues with running single process Pipelines without needing MQTT or
  Aiko Services Registrar.  Improve *main/message/mqtt.py* to only raise a
  SystemError (and not always exit), depending upon whether an MQTT connection
  is required

* Removed incorrect validation diagnostic message in PipelineImpl.validate()

* Fixed issues in Pipeline.create_frame() to handle stream arguments correctly

* Corrected imports in *media/text_io.py* to resolve an issue with
  *common_io.py:contains_all()*

* Fixed issue with multiple data sources in *image_io.py*

---

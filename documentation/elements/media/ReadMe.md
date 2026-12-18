---
title: Media PipelineElements index
description: Index of the media PipelineElement concept documents — text,
  image, video, webcam, synthetic, store / forward and audio element
  families, the file / synth / store_forward / tty / zmq DataSchemes — and
  the committed example PipelineDefinitions
type: index
audience: [developers, end-users]
status: work-in-progress
ste: adapted
source:
  - src/aiko_services/elements/media
related: [pipeline_element, data_source_target, scheme, pipeline]
version: "0.8-dev"
last_updated: 2026-09-13
---

# Media PipelineElements index

One concept document per Python module in
`src/aiko_services/elements/media/` — the standard media
[PipelineElement](../../concepts/pipeline_element.md) families built on
the [DataSource / DataTarget](../../concepts/data_source_target.md) and
[DataScheme](../../concepts/scheme.md) design.

Navigation: [elements index](../ReadMe.md) ·
[concepts guide](../../concepts/ReadMe.md)

## Module documents

| Document | Summary |
|----------|---------|
| [audio_io](audio_io.md) | Audio elements — working `AudioOutput`, an `AudioReadFile` scaffold, and a disabled legacy microphone / FFT / speaker suite |
| [elements](elements.md) | `Mock` and `NoOp` — minimal placeholder elements for scaffolding and wiring tests |
| [image_io](image_io.md) | Image sources, transforms (convert / resize / crop / overlay) and targets — files or ZeroMQ, PIL or NumPy |
| [images_to_video](images_to_video.md) | Legacy Pipeline_2020 script for images → video; superseded by `images_to_video_pipeline.json` |
| [mp4_repair](mp4_repair.md) | `merge_leading_parameter_sets()` — repairs an H.264 MP4 whose first sample holds only the parameter sets, as the Raspberry Pi hardware encoder writes |
| [scheme_file](scheme_file.md) | `file:` DataScheme — files, directories and `{}` glob/format templates; the default scheme |
| [scheme_store_forward](scheme_store_forward.md) | `store_forward://` DataScheme — as a target, names the outbox that a SegmentStoreForward Actor watches; as a source, names the inbox that a `ReadStoreForward` element reads in order |
| [scheme_synth](scheme_synth.md) | `synth://` DataScheme — synthesized video frames with the frame id and a timestamp, no camera; an extensible kind/pattern URL grammar |
| [scheme_tty](scheme_tty.md) | `tty://` DataScheme — line-oriented interactive terminal input/output |
| [scheme_zmq](scheme_zmq.md) | `zmq://` DataScheme — out-of-band record transport over ZeroMQ PUSH/PULL |
| [store_forward_base](store_forward_base.md) | `WriteStoreForward`, `ReadStoreForward`, `CommitStoreForward` — generic segment writer, ordered inbox reader and commit; `TextWriteStoreForward` / `TextReadStoreForward` with `TextCodec` |
| [store_forward_send](store_forward_send.md) | `SendStoreForward` — sends a store / forward outbox from inside a Pipeline over MQTT, HTTP or a null link, with no SegmentStoreForward Actor |
| [store_forward_io](store_forward_io.md) | `VideoWriteStoreForward` — DataTarget that groups frames into MP4 segments and writes each closed one into a store / forward outbox |
| [synthetic_io](synthetic_io.md) | `SyntheticVideoRead` — camera-less video DataSource built on the `synth://` scheme |
| [text_io](text_io.md) | Text sources, transforms and targets — files, terminal REPL or ZeroMQ; the exemplar element family |
| [video_example](video_example.md) | Legacy Pipeline_2020 branching-video demonstration with a StateMachine; dormant |
| [video_io](video_io.md) | Video file decode / sample / display / encode elements, plus `open_video_capture()` |
| [webcam_io](webcam_io.md) | `VideoReadWebcam` — live camera DataSource with hot-swappable device and live share controls |

## Example PipelineDefinitions

The twenty-three git-committed PipelineDefinitions under
`src/aiko_services/elements/media/pipelines/` — each module document's
Command-line usage section shows `aiko_pipeline create` invocations for
the pipelines it covers.

| PipelineDefinition | Module document(s) | Purpose |
|--------------------|--------------------|---------|
| `image_pipeline_0.json` | [image_io](image_io.md) | Read JPEGs (glob template) → resize → write JPEGs |
| `image_pipeline_1.json` | [image_io](image_io.md), [video_io](video_io.md) | Read JPEGs → display in a `VideoShow` window |
| `image_zmq_pipeline_0.json` | [image_io](image_io.md), [scheme_zmq](scheme_zmq.md), [video_io](video_io.md) | ZeroMQ server: receive image records → resize → display |
| `image_zmq_pipeline_1.json` | [image_io](image_io.md), [scheme_zmq](scheme_zmq.md) | ZeroMQ client: read JPEGs → resize → send image records |
| `images_to_video_pipeline.json` | [image_io](image_io.md), [video_io](video_io.md), [images_to_video](images_to_video.md) | Assemble JPEG frames into an MP4 (MP4V, 30 fps) |
| `store_forward_pipeline_0.json` | [store_forward_io](store_forward_io.md), [scheme_store_forward](scheme_store_forward.md), [synthetic_io](synthetic_io.md), [control elements](../control/elements.md) | Synthesized frames → `CaptureLimit` (30 s) → 10 s MP4 segments into a store / forward outbox |
| `synthetic_pipeline_0.json` | [synthetic_io](synthetic_io.md), [scheme_synth](scheme_synth.md), [control elements](../control/elements.md), [image_io](image_io.md), [video_io](video_io.md) | Synthesized frames → `CaptureLimit` (10 s) → resize → display |
| `synthetic_pipeline_1.json` | [synthetic_io](synthetic_io.md), [scheme_synth](scheme_synth.md), [control elements](../control/elements.md), [video_io](video_io.md) | Synthesized frames → `CaptureLimit` (10 s) → record MP4 |
| `text_pipeline_0.json` | [text_io](text_io.md), [scheme_file](scheme_file.md) | Read text files → case transform → write text files |
| `text_pipeline_1.json` | [text_io](text_io.md) | Drop-frame test: `TextSample` keeps every 2nd frame (local) |
| `text_pipeline_2.json` | [text_io](text_io.md) | Drop-frame test with `TextSample` deployed **remote** (pairs with `text_pipeline_3.json`) |
| `text_pipeline_3.json` | [text_io](text_io.md) | The remote `TextSample` Pipeline serving `text_pipeline_2.json` |
| `text_tty_pipeline_0.json` | [text_io](text_io.md), [scheme_tty](scheme_tty.md) | Interactive terminal REPL: type lines → transform → print with prompt/history |
| `text_zmq_pipeline_0.json` | [text_io](text_io.md), [scheme_zmq](scheme_zmq.md) | ZeroMQ server: receive text records → write to file |
| `text_zmq_pipeline_1.json` | [text_io](text_io.md), [scheme_zmq](scheme_zmq.md) | ZeroMQ client: read text files → send text records |
| `video_pipeline_0.json` | [video_io](video_io.md), [image_io](image_io.md) | Decode video → resize → display → re-encode (+ optional Metrics) |
| `video_pipeline_1.json` | [video_io](video_io.md) | Drop-frame test: `VideoSample` keeps every 10th frame → display |
| `video_to_images_pipeline.json` | [video_io](video_io.md), [image_io](image_io.md) | Explode a video into numbered JPEG frames (rate 0.0 = flat out) |
| `webcam_pipeline_0.json` | [webcam_io](webcam_io.md), [image_io](image_io.md), [video_io](video_io.md) | Camera → resize → display → record MP4 |
| `webcam_pipeline_1.json` | [webcam_io](webcam_io.md), [image_io](image_io.md), [video_io](video_io.md) | Camera → resize → display (press `x` to exit) |
| `webcam_pipeline_2.json` | [webcam_io](webcam_io.md), [image_io](image_io.md) | Camera → resize → write JPEG files |
| `webcam_pipeline_3.json` | [webcam_io](webcam_io.md), [image_io](image_io.md), [video_io](video_io.md) | Camera → resize → display → rolling timestamped MP4 files (`VideoWriteFiles`) |
| `webcam_zmq_pipeline_0.json` | [webcam_io](webcam_io.md), [image_io](image_io.md), [scheme_zmq](scheme_zmq.md) | Camera → resize → send image records over ZeroMQ |

## Suggested reading order

1. [text_io](text_io.md) with [scheme_file](scheme_file.md) — the
   complete, dependency-free exemplar of the element-family design
2. [scheme_tty](scheme_tty.md) and [scheme_zmq](scheme_zmq.md) — how a
   URL swaps the transport
3. [image_io](image_io.md) → [video_io](video_io.md) →
   [webcam_io](webcam_io.md) — the media families proper. Start with
   [synthetic_io](synthetic_io.md) and [scheme_synth](scheme_synth.md)
   when no camera is available. Then
   [store_forward_io](store_forward_io.md) and
   [scheme_store_forward](scheme_store_forward.md) to hand segments to
   the [StoreForward](../../concepts/store_forward.md) custodian
4. [elements](elements.md), [audio_io](audio_io.md),
   [images_to_video](images_to_video.md),
   [video_example](video_example.md) — placeholders, work-in-progress
   and legacy

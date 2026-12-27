# AfterMidnight: evidence film

The editing pipeline produces a captioned 60–120 second H.264 film from **actual locally measured results** and **two verified Sentry trace screenshots**. It never renders a fake Sentry interface. No generative video, stock footage, stock music, or cloud speech service is needed.

## What the viewer sees

1. The selected rider at midnight, recorded question paraphrased from the case.
2. Optionally the actual interactive demo, then the baseline Sentry trace of the missed trip.
3. Two clocks for a single departure, derived from the selected timetable record.
4. The corresponding corrected trace. It must match the same recorded case and seed.
5. Exact correctness, runtime failures, token-usage coverage and median end-to-end latency across the complete paired holdout (including failures).
6. How to reproduce, including the synthetic-data limitation. A read-only replay is never described as a live run.

## Generate the evidence film

Outside version control, collect the complete benchmark report and reviewed screenshots of **your own** dashboard. Capture the expanded model / timetable-tool spans and the service-day or usage attributes. Remove account email, unrelated projects, browser chrome, sensitive org paths/links, credentials and private traces from the image by cropping or *opaque* redaction before review. Do not beautify or alter metrics or hide inconvenient outcomes. Any editorial crop must be documented. Keep the original unredacted captures private; do not put them in this repo. Capture the local replay UI for the same case and seed if available.

Prepare a private JSON capture manifest. These strings are **field descriptions, not measurements**:

```json
{
  "case_id": "a verified prior-service-day holdout case",
  "seed": 42,
  "baseline": {
    "file": "sanitized-baseline.png",
    "trace_id": "exact 32-character trace ID from that benchmark row",
    "reviewed_for_privacy": true
  },
  "fixed": {
    "file": "sanitized-fixed.png",
    "trace_id": "exact 32-character trace ID from the paired row",
    "reviewed_for_privacy": true
  },
  "demo": {
    "file": "sanitized-local-replay.png",
    "reviewed_for_privacy": true
  }
}
```

The optional `demo` entry and optional `crop` rectangle (left, top, right, bottom in original pixels) may be omitted. Optional `sha256` binds each reviewed still to its bytes. In the final film the Sentry screenshots must show the actual runs: a local trace ID alone is not evidence that ingestion succeeded.

Requires Python 3.11+, an FFmpeg build providing libx264, ffprobe, Pillow, NumPy, ONNX Runtime, Piper TTS, and a locally licensed UI and monospace font (Segoe UI / Consolas on Windows or DejaVu Sans / Mono). Install `piper-tts==1.9.2` in a private environment; the renderer imports `piper_tts`. Download the two files `en_US-ljspeech-high.onnx` and `en_US-ljspeech-high.onnx.json` from the voice directory linked below and put them together; do not copy the runtime or model into the public repository.

```sh
python media/assemble_story.py reports/benchmark_report.json private/captures.json private/film.json
python media/make_demo.py private/film.json --voice-model private/voice/en_US-ljspeech-high.onnx --work private/edit --output private/AfterMidnight-Demo.mp4
```

The renderer exports MP4, matching SRT, and a QA sidecar recording SHA-256 hashes, scene times, FFprobe stream details and full Decode verification. Do not distribute the capture or edit manifests: they can contain local paths and private trace IDs.

## Voice and attribution

The script and diagrams are original for this project. A recording synthesized *offline* using Piper's `en_US-ljspeech-high` voice reads the script. It does not represent the original dataset speaker’s personal speech or endorsement. No background music.

- [Model trainer’s description and public-domain release](https://brycebeattie.com/files/tts/)
- [Piper commercial-use guide](https://github.com/OHF-Voice/piper1-gpl/blob/main/docs/COMMERCIAL_USE.md)
- [Voice model files and model card](https://huggingface.co/rhasspy/piper-voices/tree/6992629d6fdfcf57cbf19cae34e747a532a390f6/en/en_US/ljspeech/high)
- [LJ Speech Dataset, public domain; see original license text](https://keithito.com/LJ-Speech-Dataset/)

Pinned model SHA-256: `5d4f08ba6a2a48c44592eed3ce56bf85e9de3dd4e20df90541ae68a8310c029a`.
The film contains the generated narration, not the model, Piper software, or a dataset recording.

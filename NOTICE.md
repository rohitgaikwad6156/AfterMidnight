# Attribution and third-party components

AfterMidnight's agent, fictional timetable, benchmark fixture text, application UI, tests and original film script were created for this challenge by autonomous AI tools operating on Rohit Gaikwad's direction. Proposed project license: MIT (final publication is subject to owner approval). This does not relicense or distribute third-party software or model weights.

## Primary technical references and dependencies

| Component | Role | License/source |
| --- | --- | --- |
| Qwen3-1.7B | Local inference model (Q4_K_M via Ollama) | [Apache-2.0, official model card](https://huggingface.co/Qwen/Qwen3-1.7B) |
| Ollama 0.40.21 | Local model runtime | [MIT license](https://github.com/ollama/ollama/blob/main/LICENSE) and [chat usage API](https://docs.ollama.com/api/chat) |
| sentry-sdk 3.1.0 | Actual Agent Tracing | MIT; [Python SDK license](https://github.com/getsentry/sentry-python/blob/master/LICENSE), [manual Agent Tracing guide](https://docs.sentry.io/platforms/python/agent-tracing/manual-instrumentation/) |
| urllib3 2.8.1 | Installed Sentry SDK dependency (tested version) | [MIT](https://github.com/urllib3/urllib3/blob/main/LICENSE.txt) |
| certifi 2026.11.20 | Installed Sentry SDK certificate dependency (tested version) | [MPL-2.0](https://github.com/certifi/python-certifi/blob/master/LICENSE) |
| Python | Core and independent test harness | [PSF license](https://docs.python.org/3/license.html) |
| GTFS Schedule Reference | Service-day/time semantics only; no GTFS dataset copied | [GTFS documentation](https://gtfs.org/documentation/schedule/reference/#field-types) |

The repository does not include dependency source trees, license-bearing model weights or runtime binaries. Install them from their documented upstream distributions. The optional evidence-film pipeline uses FFmpeg, Pillow, NumPy, ONNX Runtime, and Piper offline speech synthesis. Their own licenses apply to those tools, which are not redistributed. Voice model usage/attribution, original narration and commercial-use links are documented in [media/README.md](media/README.md). No music, original dataset recordings, fonts, tool/runtime binaries or voice weights are bundled.

Sentry is used as a third-party service; project owners should use their own free account and review applicable terms. A free plan is sufficient for the experiment, subject to the account's quotas.

All timetable data and expected benchmark answers are fictional and generated for this specific experiment. No other competitor's source, screenshots, data or measurements were used.

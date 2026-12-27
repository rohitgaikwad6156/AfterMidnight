# AfterMidnight

**A local AI agent that knows midnight is not the end of a service day.**

AfterMidnight is a reproducible Sentry Agent Tracing experiment built around a practical problem: a rider asks for the earliest or last campus shuttle, sometimes with a wheelchair requirement. Timetables can express a Saturday 00:12 departure as Friday's **24:12** service. A civil-date-only calendar lookup may silently omit the right trip.

This is an original, fictional campus schedule and a research prototype, **not live transit advice**. It does not track a real person, campus, location, booking, or vehicle.

## Explore the evidence

[Interactive H20 benchmark replay (GitHub Pages)](https://rohitgaikwad6156.github.io/AfterMidnight/?case=H20&seed=42) · [Narrated demo (113 seconds)](https://rohitgaikwad6156.github.io/AfterMidnight/demo.html) · [MP4 file](media/AfterMidnight-Demo.mp4) · [Captions](media/AfterMidnight-Demo.srt)

![Actual H20 recorded replay](media/figures/demo-h20-replay.png)

The Pages site is a static, read-only replay from the repository's `docs/` directory. It does not call a live backend, request credentials or perform inference. The local server is deliberately separate. To host the recorded replay with GitHub Pages, select the repository's main branch and `/docs` folder as the source. The linked public URL is available only after the owner's approved publication and successful Pages deployment.

## What the agent actually does

1. Qwen3 produces a schema-constrained structured tool request from the natural-language question.
2. A genuine Python read-only timetable tool combines service calendars, date exceptions, cancellations, time windows and wheelchair-accessibility information.
3. Qwen3 selects a trip identifier from typed tool evidence. The answer is grounded against that evidence, and an unsupported answer is rejected. If accessibility is unknown rather than confirmed, the agent reports that distinction.

Both matched variants have identical model settings, prompts, tool schema and evidence-ID decoding. The baseline only examines the requested **civil date** as a service date. The corrected variant also examines the preceding service date and each relevant date through the inclusive search window. GTFS allows service times beyond 24:00; this fixture supports 00:00–47:59, in IST without daylight-saving ambiguity.

```text
Local user question
  |
  +-- invoke_agent AfterMidnight baseline / improved
        +-- chat qwen3:1.7b          # real structured plan
        +-- execute_tool lookup_departures
        +-- chat qwen3:1.7b          # real evidence-based selection
```

A genuine excluded development pilot reproduced the issue. For **2026-12-26, 00:08 IST**, Town Station → North Gate (earliest within 90 minutes), the baseline returned `SAT_TN_0100` (01:00) while the independently labeled correct trip was `HOL_TN_2412` (00:12, Friday service date 2026-12-25, recorded 24:12). A calendar-only intermediate recovered the right trip in the tool output, but the small model emitted an extra comma **inside** the identifier; grounding correctly rejected it. Both final variants use the same evidence-constrained identifier decoder to isolate the calendar change.

## Run it yourself (no API account needed)

Requirements: Python 3.11+ (measured on CPython 3.14.7, Windows), [Ollama](https://ollama.com/download) and the local Qwen3 1.7B model. No paid inference service is required. The model download is about 1.4 GB; a compatible GPU is optional (CPU latency differs).

Create a virtual environment inside your clone and install the pinned SDK:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

For macOS/Linux use `source .venv/bin/activate` instead. Start the local Ollama server if it is not already running, then download the model:

```sh
ollama serve                    # separate terminal, if not already serving
ollama pull qwen3:1.7b
ollama list
```

Use local endpoint `http://127.0.0.1:11434`; the agent rejects non-loopback model endpoints and cloud model names. Use `OLLAMA_HOST` only to change the local port. If your Ollama server does not support structured outputs, use the tested version or a compatible release.

The tested artifact was **Ollama 0.40.21**, `qwen3:1.7b`, GGUF Q4_K_M, model manifest digest
`8f68893c685c3ddff2aa3fffce2aa60a30bb2da65ca488b61fff134a4d1730e7`.
Temperature 0, seed 42, context 4096, maximum output 256 tokens per request, nonstreaming, thinking disabled, 10-minute model keep-alive. The original hardware was an NVIDIA RTX 2050 (4 GiB), Ryzen 7 7445HS and 16 GB RAM. Compare the digest recorded by the benchmark with this digest; a model tag is not immutable.

Run both versions (no Sentry credentials necessary):

```sh
python aftermidnight.py --variant baseline --question "On 2026-12-26 at 00:08 IST, find the earliest direct shuttle departure from Town Station to North Gate within 90 minutes (inclusive). Wheelchair accessibility is not required."
python aftermidnight.py --variant improved --question "On 2026-12-26 at 00:08 IST, find the earliest direct shuttle departure from Town Station to North Gate within 90 minutes (inclusive). Wheelchair accessibility is not required."
```

### Live local demo and recorded replay

```sh
python web/serve.py --model qwen3:1.7b
```

Open **http://127.0.0.1:8765/**. Choose **Live local run** to execute both genuine agents and examine their structured evidence. Choose **Recorded replay** to explore completed benchmark rows after generating `web/results.json`. A static hosted explorer is a **read-only replay of measured runs**, not publicly hosted inference. No login or testing credentials are required; see [the demo instructions](web/README.md).

## Sentry Agent Tracing

The [free Developer plan](https://dev.to/challenges/sentry-2026-12-02) includes Agent Tracing. Create a free Python project in your own account and copy its DSN into a private shell environment variable named `SENTRY_DSN`. Never paste the actual value into the repository or command history. For example, PowerShell 7:

```powershell
$env:SENTRY_DSN = Read-Host -Prompt "Your Sentry project DSN" -MaskInput
python pilot.py
python benchmark.py --model qwen3:1.7b --require-sentry
Remove-Item Env:SENTRY_DSN
```

Or bash: `read -rsp "Your Sentry project DSN: " SENTRY_DSN; export SENTRY_DSN; echo`. Without the variable, execution is local-only. SDK 3.1.0 emits manually nested spans following the [official Python instrumentation guide](https://docs.sentry.io/platforms/python/agent-tracing/manual-instrumentation/):

- `gen_ai.invoke_agent`: an independent root per run; the calendar variant and synthetic case ID are attached.
- `gen_ai.chat`: each actual local model request; `gen_ai.request.model`, `gen_ai.response.model`, `gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens` and available cache-count attributes derive from the [Ollama chat response](https://docs.ollama.com/api/chat). These totals include measured provider-reported tokens, never character estimates.
- `gen_ai.execute_tool`: the actual lookup call, arguments, results, candidate counts and searched service dates. An empty successful tool response is not mislabeled as a thrown exception.
- One shared `gen_ai.conversation.id` links actual agent and nested model/tool activity for a trial. The next independent trial has its own trace.

Use **Dashboard → AI Agents** and the AI Spans view to inspect runs and the tool's dates/candidates. Conversations is available for explicitly opted-in synthetic questions. Root duration and model/tool spans show different layers of latency. Trace IDs and an SDK flush alone are not evidence that the backend ingested the spans; dashboard confirmation is separate.

Raw interactive prompts are not included in manual trace messages by default. Fixture-only traces opt in to prompt/response content with `trace_synthetic=True` (CLI `--trace-synthetic`). Automatic integrations and user-info collection are disabled; validated tool args and fictional timetable results may still be recorded if tracing is enabled. **Do not send personal data.** Local-only tests use an explicitly labeled in-memory transport, never masquerading as Sentry dashboard evidence.

## Reproduce the matched benchmark

The experiment was prepared with 24 pre-authored held-out questions across six strata (four questions each). A separate development pilot is excluded. Independent expected labels are audited by a separate absolute-minute event-index oracle; labels are never passed to the inference agent.

```sh
python benchmark_oracle.py
python -m unittest discover -s tests -v
python benchmark.py --model qwen3:1.7b
python web/export_replay.py
```

With Sentry configured, use the `--require-sentry` flag to stop after preserving an attempted row if its trace identifier is missing or reused. This does not guarantee remote ingestion. The benchmark alternates two baseline-first and two improved-first pairs per stratum, shuffles pair order with order seed 20261227, and uses inference seed 42. All 48 attempts remain in denominators. The first cold warm-up/pilot calls are not benchmark observations. To reproduce warmed latency, run the excluded development pilot first (local-only version: `python run_pilot.py --variant baseline`, then `--variant improved`).

- **Correctness**: exact status, trip ID and local civil departure timestamp match; no partial credit.
- **Errors**: runtime/format/operational failures and semantic mismatches reported separately; failures are not removed.
- **Tokens**: actual provider input/output values summed; incomplete usage is reported as missing, not estimated.
- **Latency**: end-to-end wall clock around the actual agent run; median and nearest-rank p95; pair order helps control warm-cache effects, but hardware/cache timing noise remains.
- **Spend**: the local open-weight model has **zero metered model API fees** in this setup, not zero electricity/hardware cost. No paid service is required for reproduction.

The benchmark durably records each attempted result to `reports/runs/<run-id>/results.jsonl` and a completed report to `reports/benchmark_report.json`, all private by default. If interrupted, reuse the **same** model, fixtures, seeds and code via `--resume reports/runs/<run-id>`. The benchmark checks frozen fixture hashes. The sanitized exporter creates a public-ready replay without raw prompts/responses beyond the known synthetic questions, trace IDs, account identifiers, paths or credentials. Consult the replay for measured case-by-case evidence.

## Measured results: 24 matched synthetic cases

The completed 48-run experiment used the pinned model digest and frozen fixtures; every attempted trial is included. See the interactive recorded replay and the sanitized per-case observations in `web/results.json`.

| Measured metric | Civil-date baseline | Service-day improved |
| --- | ---: | ---: |
| Exact itinerary correctness | 11/24 (45.8%) | 19/24 (79.2%) |
| Prior-service-day stratum | 0/4 | 4/4 |
| Operational/model-format errors | 1/24 (4.2%) | 2/24 (8.3%) |
| Semantic errors (without operational failure) | 12/24 | 3/24 |
| Actual input tokens | 14,032 | 15,219 |
| Actual output tokens | 2,370 | 2,384 |
| Actual total tokens (24/24 usage measurements in both arms) | 16,402 | 17,603 |
| Median end-to-end latency | 1,562.318 ms | 1,597.070 ms |
| Nearest-rank p95 latency | 1,686.725 ms | 1,676.348 ms |
| Model calls / tool calls | 48 / 24 | 48 / 24 |

**+8 correct answers (+33.3 percentage points), not a universal fix.** Nine paired cases moved from wrong to right, one regressed, ten were correct in both, and four were incorrect in both. The improved lookup incurred about 7.3% more total input+output tokens, and median wall time was slightly higher. Operational errors also increased. We make no claim of a latency or cost reduction; both variants used zero metered model API fees on the local runtime.

### Read a real held-out example (H20)

Question: On Sunday 2026-12-27 at 00:31, can a wheelchair rider travel from Town Station to North Gate within 45 minutes?

- **Baseline** searched only the service date 2026-12-27 and returned zero candidates, so the agent reported no service. It used 609 measured tokens.
- **Improved** searched 2026-12-26 and 2026-12-27; the actual tool returned `SAT_TN_2510`, Saturday service time 25:10, Sunday civil departure 01:10, with confirmed wheelchair access in the fictional fixture. The agent selected this independently correct itinerary. It used 694 measured tokens.

This is the precise omission we debugged. The tool was executing successfully in both cases; a successful span alone cannot certify an answer's correctness. Its searched service dates and actual result make the calendar bug visible.

[Actual Sentry H20 timeline](media/figures/sentry-h20-timeline.png) shows the improved agent root, two model calls and the actual lookup tool span. The accompanying [baseline](media/figures/sentry-h20-baseline.png), [improved](media/figures/sentry-h20-fixed.png) and [Agents dashboard](media/figures/sentry-dashboard.png) captures are actual Sentry UI evidence, not reconstructed charts. Only identity/sidebar and span/conversation identifiers have been removed or masked; metrics are unchanged.

### Remaining failures (all retained)

- H07 and H10: the model chose an eligible **earlier** trip when the question required the last trip, even though the correct later candidate was present.
- H17: the question specified 12 minutes, but the model planned a 120-minute window. Typed output does not guarantee faithful query interpretation.
- H19 and H24: the model returned an inconsistent empty-result status, and the grounding validator rejected it rather than asserting unconfirmed accessibility.

These are end-to-end agent failures, not hidden or repaired against the held-out questions. We preserve the frozen evaluation. A future iteration could verify extracted constraints and deterministic extrema selection against independently collected cases rather than tuning on these holdout answers.

For measured provenance, the final core source at benchmark time had SHA-256 `5d178cf9720132204cc3af80048c67adab2d2c51487f9f89be14b7ce76247667`. The private completed report hash is `cb8bcfa357b50cc2a81c2381877215ac424dfd0207149cbee33f7a2401957602`. All 48 trials returned distinct local trace identifiers; Sentry backend ingestion is separately verified with the owner's dashboard, not inferred from the local ID.

The public replay preserves the synthetic questions, expected/observed answers, relevant typed tool evidence and measured results; it excludes raw private message payloads, trace/conversation IDs, account IDs and credentials. Unredacted raw traces and media manifests remain private.

## Limits

This is a narrow, synthetic direct-shuttle example, not a full GTFS parser or journey planner. It does not implement live schedule updates, transfers, real-world accessibility guarantees, multiple timezones or daylight-saving transitions. A small LLM can still misunderstand valid questions or choose a nonoptimal eligible result; such failures must remain visible in the benchmark. The pilot is development evidence, not an unbiased accuracy estimate. The 24 holdout questions are informative, not a claim of universal reliability.

## Repository map

- `aftermidnight.py`: actual model/tool/model agent; two calendar variants and Sentry spans.
- `fixtures/`: original synthetic timetable, independently labeled pilot and frozen held-out cases.
- `benchmark_oracle.py`, `benchmark.py`: independent oracle and matched benchmark.
- `tests/`: deterministic offline unit and contract tests (mocked model tests are explicitly not benchmark measurements).
- `web/`: responsive interactive experiment explorer, loopback live runner and sanitized replay exporter.
- `run_pilot.py` / `pilot.py`: real excluded local-memory / remote trace pilots.
- `media/`: [reproducible evidence film pipeline](media/README.md), with original narration and no music.
- `stage_public.py`: local allowlist staging/secret checks; no publishing.

## Credits and AI disclosure

Project requested by Rohit Gaikwad. **Fully autonomous AI-assisted entry:** OpenAI Dot agents developed the original prototype, synthetic fixtures, independent evaluation, implementation, tests, presentation and write-up; they executed the actual commands, inspected the real evidence and prepared the submission. Rohit provided the project direction, authorized account use, and retains final publication approval. Qwen3:1.7B is the local inference model under test; model output and benchmark metrics are generated by actual runs, not fabricated by the development assistant.

Third-party dependencies, model and protocol references are credited in [NOTICE.md](NOTICE.md). No model weights, third-party binaries, private Sentry logs, credentials or personal data are distributed here. The original project code and fictional fixture license is [MIT](LICENSE), subject to the owner's final publication approval.

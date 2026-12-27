# AfterMidnight: demo & recorded evidence explorer

A late-campus shuttle search is not safe or useful if the agent interprets the
civil date as the only timetable service date. AfterMidnight compares the
calendar-day baseline with a GTFS-aware implementation using the same local
model and fictional timetable.

**Everything here is a test harness for synthetic data. No real transit advice.**
The public explorer is a recording browser, not a hosted AI inference service.

## Run the live local demo

From the repository root, after following the core installation and Ollama
setup instructions:

~~~shell
python web/serve.py --model qwen3:1.7b
~~~

Open **http://127.0.0.1:8765/**, then choose **Live local run**.
Enter a synthetic question with two named campus stops, a date and 24-hour local
time, a wait window, earliest/last preference, and accessibility constraints.
The server uses the same agent function for baseline/improved sequentially.
Custom live queries are **not graded**. They do not alter the benchmark.

- The runner binds exclusively to 127.0.0.1, does not host a public model,
  rejects non-local Host headers/non-same-origin JSON requests and serializes comparisons.
- Ollama also uses loopback. Browser code never receives Sentry credentials.
- If SENTRY_DSN is configured in the process environment, real agent/tool/model
  spans are sent to Sentry. The raw interactive prompt is not traced.
- Use synthetic campus questions only. No personal or private data.
- No sign-in or testing credentials needed. Remove the private Sentry DSN for
  local-only testing if you prefer.
- Stop the server with Ctrl+C.

## Export and inspect measured replay

A completed matched benchmark is required:

~~~shell
python benchmark.py --model qwen3:1.7b
python web/export_replay.py
~~~

The exporter checks that all rows come from **known, independently labeled
synthetic holdout fixtures**, requires the completed benchmark, and writes
web/results.json. It drops trace/conversation identifiers and private logs,
raw input/output messages and configuration. Run the browser explorer locally
to inspect every recorded pair, case-level outcomes, measured token usage,
runtime errors, median/p95 latency, and paired correctness.

Choose **Recorded replay**. Select a fixture/seed from the dropdown.
A marked incorrect result means mismatch with the fixture's independent
expected answer. A run error is separately labeled. Empty or incomplete
data must not be replaced with sample measurements.

Optional deep link:

~~~text
http://127.0.0.1:8765/?case=<case_id>&seed=<seed>
~~~

## Public-ready static site

After publication is explicitly approved, deploy just index.html, style.css,
app.js, and the generated results.json to a static site such as GitHub Pages
on the approved public repository. No server/API is exposed. Live mode is
disabled on the static site; replay remains fully interactive.
Do not include local browser profiles, secrets, temporary results, private
trace IDs, raw Sentry URLs, private logs, or unpublished drafts in the site.
No public files or repositories are created by these commands.

The static demo is honest recorded replay. The accompanying video should
show actual agent execution and the actual Sentry dashboard, and local
run instructions allow judges to independently rerun the model and tests.

## Visual design

Dark midnight navy and warm route amber are paired with accessible mint
accents; color-independent labels, strong contrast, semantic headings, keyboard
focus and screen-reader notices are used for before/after results. The route
schematic is intentionally conceptual and does not contain measured or
real transit data. The two cards expose the looked-up service dates and
returned candidate count alongside actual results, elapsed time and token usage.
On narrow screens, cards and controls stack rather than forcing horizontal
page scroll. No external images, fonts, CDN scripts or tracking pixels.

## Evidence boundary

The recorded JSON is a sanitized local benchmark artifact, not a Sentry
dashboard export. The real screenshots in the article and video are the
independent visual evidence of Sentry ingestion. Reported latency/tokens
come from actual test/model runs; synthetic fixture values are not real
campus timetables. A zero metered model API bill does not imply zero
electricity or hardware cost.


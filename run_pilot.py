"""Run the excluded pilot using real local LLM + tool + Sentry memory transport.

No Sentry network request is possible in this script: a dummy DSN is routed
exclusively to MemoryTransport. Captures demonstrate actual serialized spans,
not dashboard ingestion. Run the benchmark separately with a real project DSN.
"""
import argparse
import hashlib
import json
import os
import sys
from datetime import datetime, timezone

import aftermidnight as a
import sentry_sdk
from sentry_sdk.transport import Transport


class MemoryTransport(Transport):
    spans = []

    def capture_envelope(self, envelope):
        for item in envelope.items:
            if item.type == "span":
                payload = json.loads(item.get_bytes())
                # SDK 3's streamed spans are bundled in a versioned payload.
                for span in payload.get("items", []):
                    attributes = {
                        k: v for k, v in span.get("attributes", {}).items()
                        if k.startswith(("gen_ai.", "aftermidnight.")) or k == "sentry.op"
                    }
                    self.spans.append({**{k: span.get(k) for k in (
                        "trace_id", "span_id", "parent_span_id", "name", "status",
                        "start_timestamp", "end_timestamp", "is_segment"
                    )}, "attributes": attributes})


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--variant", required=True, choices=["baseline", "improved"])
    args = p.parse_args()
    dummy = "https://unused@invalid.example/1"
    # Override env only in this process: never use an actual user's DSN.
    os.environ["SENTRY_DSN"] = dummy
    sentry_sdk.init(
        dsn=dummy, traces_sample_rate=1.0, default_integrations=False,
        server_name="aftermidnight-local", environment="synthetic-local-pilot",
        data_collection={"user_info": False, "gen_ai": {"inputs": False, "outputs": False}},
        transport=MemoryTransport,
    )
    a._sdk = sentry_sdk
    a._sdk_major = 3
    a._sdk_dsn = dummy
    case = json.loads((a.ROOT/"fixtures"/"pilot.json").read_text(encoding="utf-8-sig"))["cases"][0]
    timestamp = datetime.now(timezone.utc).isoformat()
    result = a.run_agent(case["question"], args.variant, case_id=case["case_id"],
                         trace_synthetic=True)
    a.flush_traces()
    payload = {
        "timestamp_utc": timestamp,
        "transport": "LOCAL_MEMORY_ONLY_NOT_SENT_TO_SENTRY",
        "source_sha256": hashlib.sha256((a.ROOT/"aftermidnight.py").read_bytes()).hexdigest(),
        "timetable_sha256": hashlib.sha256(a.TIMETABLE.read_bytes()).hexdigest(),
        "case": case,
        "result": result,
        "serialized_spans": MemoryTransport.spans,
    }
    out = a.ROOT/"evidence"
    out.mkdir(exist_ok=True)
    name = f"pilot_{args.variant}_local.json"
    path = out/name
    if path.exists():
        # Retain all previous attempts; avoid rewriting original evidence.
        path = out/f"pilot_{args.variant}_{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}_local.json"
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=True)+"\n", encoding="utf-8")
    print(json.dumps({
        "evidence_file": path.name, "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "transport": payload["transport"], "result": result,
        "span_names": [s["name"] for s in payload["serialized_spans"]],
    }, ensure_ascii=True, indent=2))
    return 0 if result["status"] != "error" and len(MemoryTransport.spans) == 4 else 1


if __name__ == "__main__":
    raise SystemExit(main())

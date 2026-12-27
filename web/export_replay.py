"""Sanitize a completed synthetic benchmark for static, public-ready replay.

This exports only explicitly approved synthetic fixture/run fields. It excludes trace IDs,
conversation IDs, raw model messages, credentials, environment values, file paths and HTTP logs.
Nothing is uploaded or published by this script.
"""
from __future__ import annotations
import argparse
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
REPORT = ROOT / "reports" / "benchmark_report.json"
DEST = HERE / "results.json"
FIXTURES = ROOT / "fixtures" / "holdout.json"

CANDIDATE_KEYS = (
    "trip_id", "departure", "arrival", "service_date", "service_departure", "wheelchair"
)
QUERY_KEYS = (
    "origin", "destination", "date", "time", "wheelchair_required", "mode", "max_wait_minutes"
)
MODEL_KEYS = (
    "stage", "requested_model", "response_model", "prompt_eval_count", "eval_count",
    "total_duration_ns", "load_duration_ns", "prompt_eval_duration_ns", "eval_duration_ns",
    "done_reason", "wall_ms", "prompt_eval_cached_count", "error_type"
)
FILTER_KEYS = (
    "examined", "route_match", "inactive_service", "cancelled", "outside_window", "not_accessible"
)
ROW_KEYS = (
    "case_id", "stratum", "question", "seed", "order", "run_order", "model", "status",
    "trip_id", "departure", "explanation", "wall_ms", "agent_wall_ms", "input_tokens",
    "output_tokens", "total_tokens", "model_calls", "tool_calls", "error_type", "correct",
    "runtime_error", "variant",
)
SUMMARY_KEYS = (
    "runs", "correct", "accuracy", "incorrect", "error_runs", "error_rate", "semantic_error_runs",
    "input_tokens", "output_tokens", "total_tokens", "median_total_tokens", "usage_coverage",
    "usage_coverage_rate", "p50_wall_ms", "p95_wall_ms", "total_model_calls", "total_tool_calls",
    "trace_id_coverage",
)
PAIR_KEYS = (
    "pairs", "baseline_only_correct", "fixed_only_correct", "both_correct", "both_incorrect",
    "median_latency_delta_ms", "pairs_with_token_counts", "median_token_delta",
)


def primitive(value):
    if value is None or type(value) in (str, int, float, bool):
        return value
    return None


def pick(value, keys):
    if not isinstance(value, dict):
        return {}
    return {k: primitive(value[k]) for k in keys if k in value}


def sanitized_evidence(value):
    if not isinstance(value, dict):
        return {}
    result = {}
    if isinstance(value.get("query"), dict):
        result["query"] = pick(value["query"], QUERY_KEYS)
    if isinstance(value.get("searched_service_dates"), list):
        result["searched_service_dates"] = [str(s) for s in value["searched_service_dates"] if isinstance(s, str)]
    if isinstance(value.get("candidates"), list):
        result["candidates"] = [pick(row, CANDIDATE_KEYS) for row in value["candidates"] if isinstance(row, dict)]
    if type(value.get("unknown_accessibility_count")) is int:
        result["unknown_accessibility_count"] = value["unknown_accessibility_count"]
    if isinstance(value.get("filter_counts"), dict):
        result["filter_counts"] = pick(value["filter_counts"], FILTER_KEYS)
    if "selected" in value:
        result["selected"] = pick(value["selected"], CANDIDATE_KEYS) if isinstance(value["selected"], dict) else None
    if isinstance(value.get("model_steps"), list):
        result["model_steps"] = [pick(row, MODEL_KEYS) for row in value["model_steps"] if isinstance(row, dict)]
    if isinstance(value.get("tool_steps"), list):
        result["tool_steps"] = [
            pick(row, ("name", "status", "wall_ms", "error_type"))
            for row in value["tool_steps"] if isinstance(row, dict)
        ]
    return result


def public_row(row):
    result = pick(row, ROW_KEYS)
    if isinstance(row.get("expected"), dict):
        result["expected"] = pick(row["expected"], ("status", "trip_id", "departure"))
    result["evidence"] = sanitized_evidence(row.get("evidence"))
    if result.get("status") == "error":
        result["explanation"] = "A recorded operational or model error occurred."
    return result


def export(source=REPORT, dest=DEST):
    data = json.loads(Path(source).read_text(encoding="utf-8-sig"))
    fixtures = json.loads(FIXTURES.read_text(encoding="utf-8-sig"))["cases"]
    known = {r["case_id"]: r for r in fixtures}
    if data.get("synthetic_data") is not True or data.get("complete") is not True:
        raise ValueError("Only a completed synthetic benchmark may be exported.")
    rows = data.get("rows")
    if not isinstance(rows, list) or not rows or len(rows) != data.get("completed_runs"):
        raise ValueError("Report row count is inconsistent.")
    keys = set()
    for row in rows:
        fixture = known.get(row.get("case_id"))
        if fixture is None or row.get("question") != fixture["question"] or row.get("expected") != fixture["expected"]:
            raise ValueError("Unexpected question or expected answer: refusing non-fixture data.")
        key = (row.get("case_id"), row.get("seed"), row.get("variant"))
        if key in keys or row.get("variant") not in ("baseline", "fixed", "improved"):
            raise ValueError("Duplicate or unexpected evaluation row.")
        keys.add(key)
    summary = data["summary"]
    final = {
        **pick(data, ("schema_version", "run_id", "created_at", "dataset_sha256", "fixture_sha256", "model", "complete", "synthetic_data", "completed_runs", "planned_runs")),
        "seeds": [s for s in data.get("seeds", []) if type(s) is int],
        "summary": {
            "baseline": pick(summary.get("baseline"), SUMMARY_KEYS),
            "fixed": pick(summary.get("fixed", summary.get("improved")), SUMMARY_KEYS),
            "paired": pick(summary.get("paired"), PAIR_KEYS),
        },
        "rows": [public_row(row) for row in rows],
    }
    target = Path(dest)
    tmp = target.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(final, ensure_ascii=False, indent=2, allow_nan=False)+"\n", encoding="utf-8")
    tmp.replace(target)
    print(f"Exported {len(rows)} actual synthetic runs to {target.name}; private trace identifiers omitted.")
    return final


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=REPORT)
    args = parser.parse_args()
    export(args.source)


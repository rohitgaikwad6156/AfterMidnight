"""Independent exhaustive civil-time oracle for the frozen synthetic timetable.

This intentionally does not import the agent or its calendar lookup. It expands
every date of every service, computes absolute minutes, and tests the hand-labeled
holdout manifest against that full expansion. The model receives only question text.
"""
from __future__ import annotations

import json
from pathlib import Path
from datetime import date, datetime, timedelta
from collections import Counter

ROOT = Path(__file__).resolve().parent

class FixtureError(ValueError):
    pass

def _validate_clock(s: str, max_hour: int) -> int:
    if not isinstance(s, str) or len(s) != 5 or s[2] != ":":
        raise FixtureError("Bad time format")
    try:
        h, m = int(s[:2]), int(s[3:])
    except ValueError:
        raise FixtureError("Bad time digits") from None
    if not (0 <= h <= max_hour and 0 <= m <= 59):
        raise FixtureError("Time outside supported fixture range")
    return h * 60 + m

def load_json(name: str):
    return json.loads((ROOT / "fixtures" / name).read_text(encoding="utf-8"))

def compile_event_index(fixture: dict) -> list[dict]:
    """Expand the entire calendar independent of any candidate date heuristic."""
    if not fixture.get("synthetic"):
        raise FixtureError("Benchmark must use synthetic fixture")
    service_ids = [s["service_id"] for s in fixture["services"]]
    trip_ids = [t["trip_id"] for t in fixture["trips"]]
    if len(set(service_ids)) != len(service_ids) or len(set(trip_ids)) != len(trip_ids):
        raise FixtureError("Duplicate ID")
    services = {s["service_id"]: s for s in fixture["services"]}
    exceptions = {(e["service_id"], e["date"]): e["type"] for e in fixture["exceptions"]}
    canceled = {(c["trip_id"], c["service_date"]) for c in fixture["cancellations"]}
    if len(exceptions) != len(fixture["exceptions"]):
        raise FixtureError("Conflicting exception")
    index = []
    for t in fixture["trips"]:
        if t["service_id"] not in services:
            raise FixtureError("Unknown service")
        if t["origin"] not in fixture["stops"] or t["destination"] not in fixture["stops"]:
            raise FixtureError("Unknown stop")
        if t["wheelchair"] not in ("yes", "no", "unknown"):
            raise FixtureError("Unknown wheelchair value")
        dep = _validate_clock(t["departure"], 47)
        arr = _validate_clock(t["arrival"], 47)
        if arr < dep:
            raise FixtureError("Arrival precedes departure")
        s = services[t["service_id"]]
        first, last = date.fromisoformat(s["start_date"]), date.fromisoformat(s["end_date"])
        days = {first + timedelta(days=i) for i in range((last-first).days + 1)}
        days.update(date.fromisoformat(day) for sid,day in exceptions if sid == s["service_id"])
        for day in sorted(days):
            iso = day.isoformat()
            enabled = first <= day <= last and day.weekday() in s["weekdays"]
            exception = exceptions.get((s["service_id"], iso))
            if exception == "add":
                enabled = True
            elif exception == "remove":
                enabled = False
            elif exception is not None:
                raise FixtureError("Unknown exception type")
            if not enabled or (t["trip_id"], iso) in canceled:
                continue
            departure = day.toordinal()*1440 + dep
            index.append({**t, "service_date":iso,"absolute_minute":departure})
    return index

def oracle_query(index: list[dict], q: dict) -> dict:
    d = date.fromisoformat(q["date"])
    start = d.toordinal() * 1440 + _validate_clock(q["time"],23)
    window = q["max_wait_minutes"]
    if type(window) is not int or window < 0 or type(q["wheelchair_required"]) is not bool:
        raise FixtureError("Bad query constraints")
    if q["mode"] not in ("earliest","last"):
        raise FixtureError("Bad query mode")
    candidates = [e for e in index if e["origin"] == q["origin"] and e["destination"] == q["destination"]
                  and start <= e["absolute_minute"] <= start + window]
    unknown = [e for e in candidates if e["wheelchair"] == "unknown"]
    if q["wheelchair_required"]:
        candidates = [e for e in candidates if e["wheelchair"] == "yes"]
    if not candidates:
        status = "unknown_accessibility" if q["wheelchair_required"] and unknown else "no_service"
        return {"status":status, "trip_id":None, "departure":None}
    candidates.sort(key=lambda r:(r["absolute_minute"], r["trip_id"]))
    chosen_time = candidates[0]["absolute_minute"] if q["mode"] == "earliest" else candidates[-1]["absolute_minute"]
    chosen = min((r for r in candidates if r["absolute_minute"] == chosen_time),key=lambda r:r["trip_id"])
    absolute = chosen["absolute_minute"]
    day, minute = divmod(absolute,1440)
    dt = date.fromordinal(day).isoformat() + f"T{minute//60:02d}:{minute%60:02d}"
    return {"status":"found","trip_id":chosen["trip_id"],"departure":dt}

def verify_manifest() -> dict:
    fixture, manifest, pilot = map(load_json, ("timetable.json","holdout.json","pilot.json"))
    index = compile_event_index(fixture)
    rows = manifest["cases"]
    strata = Counter(c["stratum"] for c in rows)
    if len(rows) != 24 or len(strata) != 6 or set(strata.values()) != {4}:
        raise FixtureError("Holdout is not the frozen stratified 24 cases")
    all_cases = rows + pilot["cases"]
    if len({c["case_id"] for c in all_cases}) != len(all_cases) or len({c["question"] for c in all_cases}) != len(all_cases):
        raise FixtureError("Duplicated holdout or leaked pilot")
    mismatches = []
    for c in all_cases:
        expected = c["expected"]
        actual = oracle_query(index,c["query"])
        if actual != expected:
            mismatches.append({"case_id":c["case_id"],"hand_label":expected,"oracle":actual})
    if mismatches:
        raise FixtureError("Independent oracle disagrees with labels: "+json.dumps(mismatches))
    return {"holdout":len(rows),"strata":dict(strata),"pilots":len(pilot["cases"]),"expanded_events":len(index)}

if __name__ == "__main__":
    print(json.dumps(verify_manifest(),indent=2))

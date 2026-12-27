"""Run the single separate development pilot against the final matched variants.

Set SENTRY_DSN privately in the process environment before invoking. No credential
is read or stored by this script. Refuse duplicate pilot execution if journal
already exists; use the saved evidence instead.
"""
import argparse
import json
import os
import time
import uuid
from benchmark import ROOT, REPORTS, check_frozen, sha_file, atomic_json, prepare_row, utc_now
from benchmark_oracle import load_json

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",choices=["pilot_remote","pilot_remote_isolated"],default="pilot_remote")
    args=parser.parse_args()
    check_frozen()
    if not os.environ.get("SENTRY_DSN"):
        raise SystemExit("SENTRY_DSN not configured; remote pilot not started")
    journal=REPORTS/(args.output+".jsonl")
    if journal.exists():
        raise SystemExit("Remote pilot journal already exists; do not duplicate")
    REPORTS.mkdir(exist_ok=True)
    case=load_json("pilot.json")["cases"][0]
    run_id="pilot-"+uuid.uuid4().hex[:10]
    model="qwen3:1.7b"
    from aftermidnight import run_agent, flush_traces
    rows=[]
    for i,variant in enumerate(("baseline","fixed"),1):
        step={"case_id":case["case_id"],"variant":variant,"order":"AB","seed":42,"run_order":i}
        conv=f"{run_id}-{variant}"
        t=time.perf_counter()
        try:
            result=run_agent(case["question"],"baseline" if variant=="baseline" else "improved",model,case_id="P01",conversation_id=conv,seed=42,trace_synthetic=True)
            err=None
        except Exception as exc:
            result=None;err=type(exc).__name__
        row=prepare_row(case,step,result,(time.perf_counter()-t)*1000,model,err,conv)
        with journal.open("a",encoding="utf-8") as fh:
            fh.write(json.dumps(row,allow_nan=False)+"\n");fh.flush();os.fsync(fh.fileno())
        rows.append(row)
        print(json.dumps({k:row.get(k) for k in ("variant","status","trip_id","departure","wall_ms","input_tokens","output_tokens","model_calls","tool_calls","trace_id","correct","error_type")}),flush=True)
    flush_traces(timeout=20.0)
    atomic_json(REPORTS/(args.output+".json"),{"schema_version":1,"run_id":run_id,"model":model,"created_at":utc_now(),"core_sha256":sha_file(ROOT/"aftermidnight.py"),"pilot_excluded_from_holdout":True,"rows":rows})
if __name__=="__main__":
    main()

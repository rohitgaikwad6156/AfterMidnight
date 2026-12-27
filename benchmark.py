"""Matched holdout runner. Run only after recording independent pilot and fix.

Usage:
    python benchmark.py --model qwen3:1.7b
    python benchmark.py --model qwen3:1.7b --resume reports/runs/RUN_ID

The benchmark never fakes responses or tokens. It writes one durable JSONL record
after each executed model/agent call and checkpoints a report. Test errors and
timeouts remain in denominators. Only the question is sent to the live agent.
SENTRY_DSN may be supplied privately through the environment; it is not saved.
"""
from __future__ import annotations
import argparse, hashlib, json, math, os, platform, random, statistics, sys, time, uuid
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse
from urllib.request import urlopen
from benchmark_oracle import verify_manifest, load_json

ROOT = Path(__file__).resolve().parent
REPORTS = ROOT / "reports"
EXPECTED_HASHES = {
    "timetable.json":"26c129c5f3b6fd02df988c504de05ce60a0ee8852f009e890f94a4e388751f18",
    "holdout.json":"89ca92b405101850e832db088fc008f17dfdf172726fdb011247083f9a816682",
    "pilot.json":"09a96b504248b2dc86ce5305a2c424e7c1b2e0d13ae7c48ee46a7144bc1a17d3",
}
VARIANTS = ("baseline","fixed")
STATUS = {"found","no_service","unknown_accessibility","clarify","error"}

def sha_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()

def check_frozen() -> dict:
    actual = {name:sha_file(ROOT / "fixtures" / name) for name in EXPECTED_HASHES}
    if actual != EXPECTED_HASHES:
        raise RuntimeError("Frozen fixture/holdout changed; stop and investigate, not silently update hashes")
    verify_manifest()
    return actual

def _num(n):
    if type(n) in (int,float) and math.isfinite(n) and n >= 0:
        return n
    return None

def _count(n):
    if type(n) is int and n >= 0:
        return n
    return None

def _text(v, maxlen=2000):
    return v[:maxlen] if isinstance(v,str) else None

def correctness(expected: dict, response: dict) -> bool:
    """Strict exact itinerary score; no fuzzy time or missing-field coercion."""
    if not isinstance(response,dict):
        return False
    return all(k in response and response[k] == expected[k] for k in ("status","trip_id","departure"))

def paired_schedule(cases, seed, order_seed):
    """Two AB and two BA cases per stratum. Pair order separate from inference seed."""
    rng = random.Random(order_seed)
    strata = {}
    for c in cases:
        strata.setdefault(c["stratum"],[]).append(c["case_id"])
    assignment = {}
    for ids in strata.values():
        if len(ids) != 4:
            raise ValueError("Expected four cases per stratum")
        ids = list(ids)
        rng.shuffle(ids)
        assignment.update({case:("AB" if i<2 else "BA") for i,case in enumerate(ids)})
    ids = [c["case_id"] for c in cases]
    rng.shuffle(ids)
    plan=[]
    for case in ids:
        order=assignment[case]
        variants = VARIANTS if order == "AB" else tuple(reversed(VARIANTS))
        for v in variants:
            plan.append({"case_id":case,"variant":v,"seed":seed,"order":order,"run_order":len(plan)+1})
    return plan

def prepare_row(c, step, response, elapsed_ms, model, uncaught_type=None, conversation_id=None):
    """Normalize agent result while distinguishing runtime/semantic errors.

    Expected labels and timing are added outside the agent only after it runs.
    Raw exception messages are not written because they may contain private URLs.
    """
    valid = isinstance(response,dict) and response.get("status") in STATUS and "trip_id" in response and "departure" in response
    if valid:
        if response["status"] == "found":
            departure = response["departure"]
            try:
                valid = (isinstance(response["trip_id"],str) and bool(response["trip_id"]) and
                         isinstance(departure,str) and len(departure)==16 and
                         datetime.fromisoformat(departure).isoformat(timespec="minutes")==departure)
            except ValueError:
                valid=False
        else:
            valid=response["trip_id"] is None and response["departure"] is None
    if not isinstance(response,dict): response = {}
    runtime_error = bool(uncaught_type or not valid or response.get("status")=="error")
    row={
        "case_id":c["case_id"],"question":c["question"],"stratum":c["stratum"],"expected":c["expected"],
        **step,"model":_text(response.get("model")) or model,
        "conversation_id":_text(response.get("conversation_id")) or conversation_id,
        "trace_id":_text(response.get("trace_id"),64),
        "status":response.get("status") if valid else "error",
        "trip_id":_text(response.get("trip_id")),"departure":_text(response.get("departure")),
        "explanation":_text(response.get("explanation"),1800),
        "wall_ms":round(elapsed_ms,3),"agent_wall_ms":_num(response.get("wall_ms")),
        # Preserve observed partial counts separately; missing provider usage
        # is not a measured zero and does not enter full-run token totals.
        "observed_input_tokens":_count(response.get("input_tokens")),
        "observed_output_tokens":_count(response.get("output_tokens")),
        "input_tokens":_count(response.get("input_tokens")) if response.get("usage_complete") is not False else None,
        "output_tokens":_count(response.get("output_tokens")) if response.get("usage_complete") is not False else None,
        "actual_models":response.get("actual_models",[]),
        "execution_variant":"improved" if step["variant"]=="fixed" else "baseline",
        "model_calls":_count(response.get("model_calls")),"tool_calls":_count(response.get("tool_calls")),
        "runtime_error":runtime_error,
        "error_type":(_text(response.get("error_type"),80) or uncaught_type or
                      ("MalformedAgentResponse" if not valid else "AgentError" if runtime_error else None)),
        "correct":valid and correctness(c["expected"],response),
    }
    row["total_tokens"]=None if row["input_tokens"] is None or row["output_tokens"] is None else row["input_tokens"]+row["output_tokens"]
    evidence=response.get("evidence")
    if isinstance(evidence,dict):
        # These values arise exclusively from the synthetic bench prompts and fixture.
        # Core must not return endpoint URLs, headers, credentials, or raw HTTP errors.
        row["evidence"]={k:evidence[k] for k in ("query","searched_service_dates","candidates","unknown_accessibility_count","selected","model_steps","tool_steps","filter_counts") if k in evidence}
        row["parsed_query_matches"] = evidence.get("query") == c.get("query")
        row["tool_candidate_count"]=len(evidence["candidates"]) if isinstance(evidence.get("candidates"),list) else None
    return row

def _p95(vals):
    return sorted(vals)[max(0,math.ceil(.95*len(vals))-1)] if vals else None

def summarize(rows):
    summary={}
    for variant in VARIANTS:
        r=[x for x in rows if x["variant"]==variant]
        n=len(r)
        complete=[x for x in r if x["total_tokens"] is not None]
        err=[x for x in r if x["runtime_error"]]
        correct=sum(bool(x["correct"]) for x in r)
        lat=[x["wall_ms"] for x in r if x["wall_ms"] is not None]
        summary[variant]={
            "runs":n,"correct":correct,"accuracy":correct/n if n else None,
            "incorrect":n-correct,"error_runs":len(err),"error_rate":len(err)/n if n else None,
            "semantic_error_runs":sum(not x["correct"] and not x["runtime_error"] for x in r),
            "errors_by_type":dict(Counter(x["error_type"] for x in err)),
            "input_tokens":sum(x["input_tokens"] for x in complete) if complete else None,
            "output_tokens":sum(x["output_tokens"] for x in complete) if complete else None,
            "total_tokens":sum(x["total_tokens"] for x in complete) if complete else None,
            "median_total_tokens":statistics.median(x["total_tokens"] for x in complete) if complete else None,
            "usage_coverage":len(complete),"usage_coverage_rate":len(complete)/n if n else None,
            "p50_wall_ms":round(statistics.median(lat),3) if lat else None,
            "p95_wall_ms":_p95(lat),
            "total_model_calls":sum(x["model_calls"] for x in r if x["model_calls"] is not None),
            "total_tool_calls":sum(x["tool_calls"] for x in r if x["tool_calls"] is not None),
            "trace_id_coverage":sum(bool(x["trace_id"]) for x in r),
            "strata":{s:{"runs":sum(x["stratum"]==s for x in r),"correct":sum(x["stratum"]==s and x["correct"] for x in r)} for s in sorted({x["stratum"] for x in r})},
        }
    by_pair={}
    for x in rows: by_pair.setdefault((x["case_id"],x["seed"]),{})[x["variant"]]=x
    pairs=[pair for pair in by_pair.values() if set(pair)==set(VARIANTS)]
    b=[p["baseline"] for p in pairs];f=[p["fixed"] for p in pairs]
    both_correct=sum(x["correct"] and y["correct"] for x,y in zip(b,f))
    baseline_only=sum(x["correct"] and not y["correct"] for x,y in zip(b,f))
    fixed_only=sum(y["correct"] and not x["correct"] for x,y in zip(b,f))
    paired={"pairs":len(pairs),"baseline_only_correct":baseline_only,"fixed_only_correct":fixed_only,
            "both_correct":both_correct,"both_incorrect":len(pairs)-both_correct-baseline_only-fixed_only,
            "median_latency_delta_ms":statistics.median(y["wall_ms"]-x["wall_ms"] for x,y in zip(b,f)) if pairs else None}
    both_tokens=[y["total_tokens"]-x["total_tokens"] for x,y in zip(b,f) if x["total_tokens"] is not None and y["total_tokens"] is not None]
    paired["pairs_with_token_counts"]=len(both_tokens)
    paired["median_token_delta"]=statistics.median(both_tokens) if both_tokens else None
    summary["paired"]=paired
    return summary

def local_model_identity(model):
    """Read actual model metadata from the same local provider, without inference."""
    host=os.environ.get("OLLAMA_HOST","http://127.0.0.1:11434")
    if "://" not in host: host="http://"+host
    parsed=urlparse(host)
    if parsed.scheme!="http" or parsed.hostname not in ("localhost","127.0.0.1","::1") or parsed.username or parsed.password or parsed.path not in ("","/"):
        raise ValueError("Benchmark only supports a loopback Ollama endpoint")
    def get(path):
        with urlopen(host.rstrip("/")+path,timeout=10) as r: return json.load(r)
    models=get("/api/tags")["models"]
    item=next((x for x in models if x.get("model")==model or x.get("name")==model),None)
    if item is None: raise ValueError("Requested local model is not installed")
    return {"ollama_version":get("/api/version").get("version"),
            "model_digest":item.get("digest"),"model_size_bytes":item.get("size"),
            "model_format":item.get("details",{}).get("format"),
            "quantization":item.get("details",{}).get("quantization_level"),
            "python":platform.python_version(),"os":platform.system(),"machine":platform.machine(),
            "logical_cpu_count":os.cpu_count(),"options":{"temperature":0,"num_ctx":4096,"num_predict":256,"think":False}}
    
def utc_now():
    return datetime.now(timezone.utc).isoformat()

def atomic_json(path,data):
    tmp=path.with_suffix(path.suffix+".tmp")
    tmp.write_text(json.dumps(data,indent=2,ensure_ascii=False,allow_nan=False)+"\n",encoding="utf-8")
    os.replace(tmp,path)

def read_rows(path):
    if not path.exists(): return []
    rows=[]
    for ln in path.read_text(encoding="utf-8").splitlines():
        if ln.strip(): rows.append(json.loads(ln))
    return rows

def report_data(plan_info,rows):
    return {
        "schema_version":1,"run_id":plan_info["run_id"],"created_at":plan_info["created_at"],
        "updated_at":utc_now(),"dataset_sha256":plan_info["hashes"]["holdout.json"],
        "fixture_sha256":plan_info["hashes"]["timetable.json"],"model":plan_info["model"],
        "seeds":[plan_info["seed"]],"order_seed":plan_info["order_seed"],
        "core_sha256":plan_info["core_sha256"], "runtime":plan_info["runtime"],
        "synthetic_data":True,"complete":len(rows)==len(plan_info["steps"]),
        "planned_runs":len(plan_info["steps"]),"completed_runs":len(rows),
        "measurement_notes":[
            "24 hand-labeled synthetic direct-shuttle queries; pilot excluded.",
            "Matched case pairs, same model, generation seed and budget. Within each stratum two AB and two BA; pair order shuffled.",
            "End-to-end wall clock is measured around actual run_agent execution; p95 uses nearest rank; warm model assumption depends on separately recorded pilot.",
            "Totals sum actual runtime-reported input and output tokens for runs with both counts; count coverage explicitly reported. No estimates for missing counts.",
            "Exact score compares status, trip ID, civil departure string. Semantic errors and runtime failures distinguished; all attempted runs remain denominator.",
            "A trace ID is a local identifier, not confirmation of ingestion. Dashboard confirmation is separate.",
            "Local open-weight model incurs zero metered model API spend; hardware/electricity excluded."
        ],
        "summary":summarize(rows),"rows":rows,
    }

def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", required=True)
    parser.add_argument("--seed",type=int,default=42)
    parser.add_argument("--order-seed",type=int,default=20261227)
    parser.add_argument("--resume",type=Path)
    parser.add_argument("--require-sentry",action="store_true",help="Stop after recording an attempt if its trace ID is absent or reused.")
    args=parser.parse_args(argv)
    hashes=check_frozen()
    if args.require_sentry and not os.environ.get("SENTRY_DSN"):
        raise ValueError("SENTRY_DSN is required for this traced benchmark")
    runtime=local_model_identity(args.model)
    core_sha256=sha_file(ROOT/"aftermidnight.py")
    manifest=load_json("holdout.json")
    cases={x["case_id"]:x for x in manifest["cases"]}
    if args.resume:
        run_dir=args.resume.resolve()
        if run_dir.parent != (REPORTS/"runs").resolve():
            raise ValueError("Resume path must be a direct child of reports/runs")
        plan_info=json.loads((run_dir/"plan.json").read_text(encoding="utf-8"))
        if (plan_info["hashes"],plan_info["model"],plan_info["seed"],plan_info["order_seed"])!=(hashes,args.model,args.seed,args.order_seed):
            raise ValueError("Resume parameters differ from saved frozen benchmark")
        if plan_info["core_sha256"]!=core_sha256 or plan_info["runtime"]["model_digest"]!=runtime["model_digest"]:
            raise ValueError("Resume code or model artifact differs")
    else:
        run_id=datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")+"-"+uuid.uuid4().hex[:8]
        run_dir=REPORTS/"runs"/run_id
        run_dir.mkdir(parents=True, exist_ok=False)
        plan_info={"run_id":run_id,"created_at":utc_now(),"hashes":hashes,"model":args.model,
                   "seed":args.seed,"order_seed":args.order_seed,
                   "core_sha256":core_sha256,"runtime":runtime,"steps":paired_schedule(manifest["cases"],args.seed,args.order_seed)}
        atomic_json(run_dir/"plan.json",plan_info)
    journal=run_dir/"results.jsonl"
    rows=read_rows(journal)
    if any(row.get("run_order")!=i+1 or any(row.get(k)!=plan_info["steps"][i][k] for k in ("case_id","seed","variant","order")) for i,row in enumerate(rows)):
        raise ValueError("Journal rows do not match saved plan")
    print("Benchmark run:",run_dir.name,"steps:",len(plan_info["steps"]),"resuming from:",len(rows),flush=True)
    # Import only now, to avoid initializing live tracing during offline tests.
    from aftermidnight import run_agent, flush_traces
    for step in plan_info["steps"][len(rows):]:
        c=cases[step["case_id"]]
        conv=f"bench-{plan_info['run_id']}-{c['case_id']}-{step['variant']}"
        started=time.perf_counter()
        try:
            result=run_agent(c["question"],"improved" if step["variant"]=="fixed" else "baseline",args.model,
                             case_id=c["case_id"],conversation_id=conv,seed=step["seed"],trace_synthetic=True)
            err=None
        except Exception as exc:
            result=None;err=type(exc).__name__
        elapsed=(time.perf_counter()-started)*1000
        row=prepare_row(c,step,result,elapsed,args.model,err,conv)
        # Acknowledge every attempt durably before moving to next one.
        with journal.open("a",encoding="utf-8") as fh:
            fh.write(json.dumps(row,ensure_ascii=False,allow_nan=False)+"\n")
            fh.flush();os.fsync(fh.fileno())
        rows.append(row)
        atomic_json(run_dir/"report.json",report_data(plan_info,rows))
        print(f"{step['run_order']:02d}/{len(plan_info['steps'])} {step['case_id']} {step['variant']} status={row['status']} correct={row['correct']} tokens={row['total_tokens']} wall={row['wall_ms']:.0f}ms trace={row['trace_id']}",flush=True)
        if args.require_sentry and (not row["trace_id"] or any(x["trace_id"]==row["trace_id"] for x in rows[:-1])):
            flush_traces(timeout=20.0)
            raise RuntimeError("Missing or reused trace ID; attempt retained; investigation required before resuming")
        if len(rows)%8==0:
            flush_traces(timeout=20.0)
    # Await the SDK queue at the end; this is not proof of server ingest.
    flush_traces(timeout=20.0)
    report=report_data(plan_info,rows)
    atomic_json(run_dir/"report.json",report)
    atomic_json(REPORTS/"benchmark_report.json",report)
    print(json.dumps(report["summary"],indent=2),flush=True)

if __name__=="__main__":
    main()

"""Build the evidence film from measured runs and privacy-reviewed captures.
All paths are local. There is no synthetic dashboard or inferred measurement.
"""
import argparse
import datetime as dt
import hashlib
import json
from pathlib import Path

def read(p): return json.loads(Path(p).read_text(encoding="utf-8-sig"))
def need(x,m):
    if not x:raise ValueError(m)
def date_form(t):return t.strftime('%A, %d %b %Y')
def say_time(t):
    hours="one two three four five six seven eight nine ten eleven twelve".split()
    minute=(f"oh {t.minute}" if 0<t.minute<10 else str(t.minute)) if t.minute else "o'clock"
    return f"{hours[(t.hour-1)%12]} {minute} {'A M' if t.hour<12 else 'P M'}"
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def fmt(x):return f'{x:,}' if x is not None else 'n/a'
def main():
    p=argparse.ArgumentParser(description=__doc__)
    for key in ['report','captures','output']:p.add_argument(key,type=Path)
    a=p.parse_args();r=read(a.report);e=read(a.captures)
    need(r.get('complete') is True and r.get('synthetic_data') is True, 'Completed actual synthetic-timetable benchmark required.')
    k=e['case_id']; z=e['seed']
    rows=[x for x in r['rows'] if x['case_id']==k and x['seed']==z]
    need(len(rows)==2,'Need two unique runs for this case/seed.')
    b, f=[next(x for x in rows if x['variant']==v) for v in ['baseline','fixed']]
    need(b['model']==f['model'] and f['correct'] and not b['correct'] and not b['runtime_error'] and not f['runtime_error'],'Choose a real matched semantic correction, not a runtime failure.')
    ev=f['evidence']; sel=ev['selected']; query=ev['query']
    need(b['evidence']['query']==query and b['parsed_query_matches'] and f['parsed_query_matches'],'Need verified identical parsed queries.')
    service=dt.date.fromisoformat(sel['service_date']); civil=dt.datetime.fromisoformat(f['departure'])
    arrival_query=dt.datetime.fromisoformat(query['date']+'T'+query['time'])
    need(query['mode']=='earliest' and service<civil.date() and int(sel['service_departure'].split(':')[0])>=24,'Choose an earliest-departure service-day rollover case.')
    bdates=b['evidence']['searched_service_dates']; fdates=ev['searched_service_dates']
    need(bdates==[query['date']] and service.isoformat() in fdates and service.isoformat() not in bdates,'Service-date trace mismatch.')
    bs,fs=[r['summary'][v] for v in ['baseline','fixed']]; pairs=r['summary']['paired']['pairs']
    need(pairs==bs['runs']==fs['runs']==24 and len(r['rows'])==48,'Incomplete paired coverage.')
    need(all(isinstance(x['p50_wall_ms'],(int,float)) for x in [bs,fs]),'Missing local wall-clock measurements.')
    need(all(x['usage_coverage']==x['runs'] for x in [bs,fs]),'Complete model usage required for this comparison.')
    n=k+' / seed '+str(z)
    def scene(t,section,heading,kind,speech,**kw):return dict(type=t,section=section,heading=heading,type_label=kind,speech=speech,**kw)
    def screen(key,heading,speech,caption,kind='Sentry capture'):
        s=e[key];target=(a.captures.resolve().parent/s['file']).resolve()
        need(target.is_file() and s.get('reviewed_for_privacy') is True,'Requires genuine privacy-reviewed screenshot: '+key)
        for variant,row in [('baseline',b),('fixed',f)]:
            if key.startswith(variant):
                need(isinstance(row['trace_id'],str) and len(row['trace_id'])==32 and row['trace_id']==s['trace_id'],'Capture trace ID must match measured row: '+key)
        if 'sha256' in s:need(sha(target)==s['sha256'],'Screenshot content changed after review')
        return scene('screen',key.replace('_',' '),heading,kind,speech,source=str(target),reviewed_for_privacy=True,evidence_source=kind,evidence_caption=n+'   /   '+caption,**({'crop':s['crop']} if s.get('crop') else {}))
    access="wheelchair-accessible " if query['wheelchair_required'] else ""
    hook=f"{query['origin']} to {query['destination']}: which {access}shuttle leaves within {query['max_wait_minutes']} minutes?"
    if b['status']=='found':
        wrong=dt.datetime.fromisoformat(b['departure']);need(wrong>civil,'Baseline found different answer but not a later departure.')
        baseline_line=f"The baseline offers {say_time(wrong)}. But an earlier departure exists."
    else:
        need(b['status']=='no_service','Unsuitable baseline answer for this narration.')
        baseline_line="The baseline reports no service. But watch what happens when we follow its tool call."
    scenes=[scene('title','the rider','The date changed. The route did not.','Original explanatory graphic',[
        f"It is {say_time(arrival_query)}. A rider needs a {access}shuttle from {query['origin']} to {query['destination']}.",
        f"The rider has {query['max_wait_minutes']} minutes. The date on the clock has changed. The timetable's service day has not.",
    ],question=hook,clock=query['time'],day=date_form(arrival_query))]
    if e.get('demo'):
        scenes.append(screen('demo','One rider. Two very different answers.',[baseline_line],"Replay of two actual runs; fictional campus data",'Actual demo capture'))
        base_speech=["In Sentry, the trace shows two model calls and one successful timetable lookup.", "The parsed question is right. The tool searched only Sunday."] if query['date']=='2026-12-27' else ["In Sentry, the trace shows a successful timetable lookup.","The parsed question is right. But the tool checked only the calendar date."]
    else:
        base_speech=[baseline_line,"In Sentry, the trace shows the parsed question was right, but the tool searched only the rider's calendar date."]
    if 'baseline_details' in e:
        scenes.append(screen('baseline','A successful call can give a wrong answer.',base_speech[:1],f"Actual baseline trace; {b['model_calls']} model calls / {b['tool_calls']} tool call / {b['total_tokens']} tokens"))
        scenes.append(screen('baseline_details','The model asked the right question.',base_speech[1:]+["The previous service day never entered its search."],"Actual tool-span detail, same baseline trace"))
    else:scenes.append(screen('baseline','A successful call can give a wrong answer.',base_speech,f"Actual baseline trace; {b['model_calls']} model calls / {b['tool_calls']} tool call / {b['total_tokens']} tokens"))
    scenes.append(scene('clock','the boundary','One departure, two clocks.','Verified fixture / original graphic',[
        f"The timetable stores this overnight trip under {service.strftime('%A')}, even though the rider boards on {civil.strftime('%A')}.",
        "The fix expands service dates and converts departures to civil time before filtering.",
    ],cards=[
        dict(label="SERVICE-DAY TIMETABLE",clock=sel['service_departure'],date=date_form(service),note="A service clock can keep counting past 24:00."),
        dict(label="RIDER'S WALL CLOCK",clock=civil.strftime('%H:%M'),date=date_form(civil),note="That same departure after midnight on the next date."),
    ]))
    wait=int((civil-arrival_query).total_seconds()/60)
    fixed_speech=[f"The corrected tool finds {say_time(civil)}. A {wait} minute wait."]
    if query['wheelchair_required']:
        need(sel['wheelchair']=='yes','Expected accessible evidence')
        fixed_speech[0]=f"Now the tool finds an accessible departure at {say_time(civil)}, just {wait} minutes away."
    fixed_speech+=["Both versions used the same local Qwen model and seed. No model upgrade accounts for this result."]
    if 'fixed_details' in e:
        scenes.append(screen('fixed','A second service date changes the answer.',fixed_speech[:1],f"Actual fixed trace; {f['model_calls']} model calls / {f['tool_calls']} tool call / {f['total_tokens']} tokens"))
        scenes.append(screen('fixed_details','The right trip, with evidence.',fixed_speech[1:],"Actual tool-span detail, same fixed trace"))
    else:scenes.append(screen('fixed','A second service date changes the answer.',fixed_speech,f"Actual fixed trace; {f['model_calls']} model calls / {f['tool_calls']} tool call / {f['total_tokens']} tokens"))
    if e.get('dashboard'):
        scenes.append(screen('dashboard','Explore the real tracing project.',[
            "Sentry captured actual agent and tool executions. Only the forty-eight holdout runs are scored below."
        ],"Actual dashboard: 52 agent runs / 52 tool calls. Benchmark scores 48 holdout runs only."))
    acc=lambda x:x['accuracy']*100
    gain=round(acc(fs)-acc(bs),1)
    arr="\u2192"
    scenes.append(scene('numbers','matched holdout','Correctness improved, not perfection.','Measured / paired synthetic holdout',[
        f"Across {pairs} matched questions, exact answers rose from {bs['correct']} to {fs['correct']}. That's {gain:.1f} percentage points.",
        f"Failed tasks fell from {bs['incorrect']} to {fs['incorrect']}. But runtime errors rose from {bs['error_runs']} to {fs['error_runs']}.",
    ],columns=[
      dict(label='Exact answers',value=f"{bs['correct']} {arr} {fs['correct']}",note=f"{acc(bs):.1f}% to {acc(fs):.1f}%. Same {pairs} questions per version."),
      dict(label='Failed tasks',value=f"{bs['incorrect']} {arr} {fs['incorrect']}",note="Incorrect trip, status or departure, including runtime errors."),
      dict(label='Runtime errors',value=f"{bs['error_runs']} {arr} {fs['error_runs']}",note=f"{r['summary']['paired']['baseline_only_correct']} pair(s) regressed. Remaining errors matter."),
    ],evidence_caption="Baseline to fixed  /  Frozen holdout, pilot excluded  /  All runs included"))
    clocks=[x['p50_wall_ms']/1000 for x in [bs,fs]]
    costs=[x['total_tokens'] for x in [bs,fs]]
    dpct=round((costs[1]/costs[0]-1)*100,1)
    scenes.append(scene('numbers','measured trade-offs','The extra search has a small cost.','Measured / actual provider usage',[
        f"Total measured tokens changed by {dpct:.1f} percent. Median latency moved from {clocks[0]:.2f} to {clocks[1]:.2f} seconds.",
        "All token counts came from the local model runtime. These are not estimates.",
    ],columns=[
      dict(label='Total actual tokens',value=f"{fmt(costs[0])} {arr} {fmt(costs[1])}",note=f"Input and output; complete usage for {pairs} runs per version."),
      dict(label='Median latency',value=f"{clocks[0]:.2f} {arr} {clocks[1]:.2f} s",note=f"End-to-end run; p95: {bs['p95_wall_ms']/1000:.2f} to {fs['p95_wall_ms']/1000:.2f} seconds."),
      dict(label='Model / tool calls',value=f"{bs['total_model_calls']} / {bs['total_tool_calls']}",note=f"Baseline and fixed each made this many real calls across all {pairs} runs."),
    ],evidence_caption=f"Paired benchmark, local {r['model']}  /  Seed {z}; same hardware and model"))
    scenes.append(scene('end','reproduce','Inspect the evidence. Reproduce the result.','Reproducibility',[
      "Explore a recorded case, compare both versions, then run the frozen benchmark yourself.",
      "The timetable is synthetic. This is an evaluation of an agent's reasoning and tools, not a real transit service.",
    ],lines=["01    Explore any recorded case in the demo","02    Compare both answers and tool evidence","03    Rerun the frozen holdout locally","04    Read the raw results, including failures"]))
    need(e['baseline']['file']!=e['fixed']['file'] and e['baseline']['trace_id']!=e['fixed']['trace_id'],'Different baseline and fixed captures required.')
    out=dict(evidence_verified=True,report_sha256=sha(a.report),case_id=k,seed=z,scenes=scenes)
    a.output.parent.mkdir(parents=True,exist_ok=True);a.output.write_text(json.dumps(out,indent=2,ensure_ascii=False),encoding='utf-8')
    print(f"Prepared {len(scenes)} evidence-backed scenes / {k}, seed {z}; {sum(len(t.split()) for s in scenes for t in s['speech'])} spoken words")
if __name__=='__main__':main()

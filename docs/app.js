(() => {
  "use strict";
  const $ = id => document.getElementById(id);
  const STATIC_MODE = document.documentElement.dataset.aftermidnightMode === "static";
  const state = {mode:"replay", report:null, rows:[], pairs:[], server:false, selected:null, busy:false};
  const integer = x => typeof x === "number" && Number.isFinite(x) && x >= 0 ? x.toLocaleString("en-US",{maximumFractionDigits:0}) : "—";
  const count = x => Array.isArray(x)?x.length:x;
  const validNum = x => typeof x==="number" && Number.isFinite(x) && x>=0;
  const tokens = r => validNum(r.input_tokens) && validNum(r.output_tokens) ? r.input_tokens+r.output_tokens : null;
  const seconds = x => validNum(x) ? (x/1000).toFixed(2)+" s" : "—";
  const ratio = (a,b) => validNum(a)&&validNum(b)&&b>0 ? (100*a/b).toFixed(1)+"%" : "—";
  const human = x => typeof x==="string" ? x.replaceAll("_"," ") : "Unknown";
  const string = x => typeof x==="string" && x.trim() ? x : "—";
  const safe = x => x === null || x === undefined ? "—" : typeof x==="object" ? JSON.stringify(x) : String(x);
  const statuses={found:"Departure found",no_service:"No service found",unknown_accessibility:"Accessibility unverified",clarify:"Clarification needed",error:"Run error"};
  const canonical = x => x==="improved"||x==="fixed"?"fixed":x==="baseline"?"baseline":null;
  function el(tag,cls,txt){
    const node=document.createElement(tag);
    if(cls)node.className=cls;
    if(txt!==undefined)node.textContent=txt;
    return node;
  }
  function clear(node){node.replaceChildren();}
  function setNotice(msg,tone=""){ $("notice").textContent=msg; $("notice").dataset.tone=tone; }
  function outcome(r){
    if(!r)return "—";
    if(r.status==="found") return r.departure ? String(r.departure).replace("T"," ").replace(/(?:\+05:30|Z)$/,"") : "Departure found";
    return statuses[r.status]||human(r.status);
  }
  function buildExpected(r){
    const e=r?.expected;
    if(!e)return "Expected: not scored";
    if(typeof e==="string")return "Expected: "+e;
    const phrase=e.status==="found" ? [e.departure,e.trip_id].filter(Boolean).join(" · ") || "Departure found" : (statuses[e.status]||human(e.status));
    return "Expected: "+phrase;
  }
  function placeholder(target, message="Awaiting result", detail="Real agent output will appear here."){
    clear(target);
    const box=el("div","empty");
    box.append(el("span","empty-icon","—"),el("strong","",message),el("small","",detail));
    target.append(box);
  }
  function appendStat(grid,label,value){
    const box=el("div"), lab=el("span","",label), n=el("strong","",value);
    box.append(lab,n);grid.append(box);
  }
  function renderResult(id,r,live=false){
    const target=$(id);
    if(!r){placeholder(target,"No result","No run for this variant in the selected pair.");return;}
    clear(target);
    const flag=el("span","outcome-pill"+(r.correct===true?" correct":r.correct===false?" wrong":""),r.correct===true?"✓ Correct":r.correct===false?"✗ Incorrect":live?"Unscored live run":"Not scored");
    const header=el("div","outcome-line");
    header.append(flag,el("span","subtle",r.error_type?"Recorded error: "+human(r.error_type):"Status: "+(statuses[r.status]||human(r.status))));
    target.append(header,el("div","outcome-title",outcome(r)));
    if(r.trip_id)target.append(el("div","outcome-detail","Trip: "+r.trip_id+" · Times are local (IST)"));
    if(r.explanation)target.append(el("p","explanation",String(r.explanation)));
    const grid=el("div","run-stats");
    appendStat(grid,"Model tokens",integer(tokens(r)));
    appendStat(grid,"Wall time",seconds(r.wall_ms));
    appendStat(grid,"Model calls",integer(count(r.model_calls)));
    appendStat(grid,"Tool calls",integer(count(r.tool_calls)));
    target.append(grid);
    if(validNum(r.input_tokens)||validNum(r.output_tokens))target.append(el("p","outcome-detail",integer(r.input_tokens)+" input · "+integer(r.output_tokens)+" output tokens"));
    if(live && r.trace_id)target.append(el("p","outcome-detail","Sentry trace ID: "+String(r.trace_id)));
    const ev=r.evidence;
    if(ev && Array.isArray(ev.searched_service_dates)){
      const box=el("div","lookup-evidence");
      box.append(el("span","lookup-label","SERVICE DATES SEARCHED"));
      const days=el("div","date-chips");
      ev.searched_service_dates.forEach(day=>days.append(el("span","date-chip",String(day))));
      if(!ev.searched_service_dates.length)days.append(el("span","subtle","None reported"));
      box.append(days);
      if(Array.isArray(ev.candidates))box.append(el("p","outcome-detail",ev.candidates.length+" eligible candidate"+(ev.candidates.length===1?"":"s")+" returned"));
      if(ev.selected?.service_date && ev.selected?.service_departure){
        box.append(el("p","service-proof","Selected trip: "+ev.selected.service_date+" · GTFS "+ev.selected.service_departure));
      }
      target.append(box);
    }
    if(r.evidence && typeof r.evidence==="object" && Object.keys(r.evidence).length){
      const d=el("details"),s=el("summary","","View recorded lookup evidence"),pre=el("pre");
      pre.textContent=JSON.stringify(r.evidence,null,2);
      d.append(s,pre);target.append(d);
    }
  }
  function groupPairs(rows){
    const groups=new Map();
    rows.forEach(r=>{
      if(!r || !canonical(r.variant)||!r.case_id)return;
      const key=JSON.stringify([String(r.case_id),String(r.seed??"default")]);
      if(!groups.has(key))groups.set(key,{key,case_id:r.case_id,seed:r.seed,stratum:r.stratum,question:r.question,expected:r.expected});
      const g=groups.get(key);
      g[canonical(r.variant)]=r;
    });
    return [...groups.values()];
  }
  function selectPair(){
    const g=state.pairs.find(p=>p.key===$("caseSelect").value);
    state.selected=g||null;
    $("useCase").disabled=!g || !g.question || state.busy;
    if(state.mode!=="replay")return;
    if(!g){
      $("caseMeta").textContent="RECORDED EVALUATION";
      $("questionText").textContent="No measured case loaded yet.";
      $("expectedText").textContent="Expected answer: not available";
      placeholder($("baselineResult"));
      placeholder($("fixedResult"));
      return;
    }
    $("caseMeta").textContent="RECORDED REPLAY · "+g.case_id+" · SEED "+safe(g.seed)+(g.stratum?" · "+human(g.stratum).toUpperCase():"");
    $("questionText").textContent=string(g.question);
    $("expectedText").textContent=buildExpected(g);
    renderResult("baselineResult",g.baseline);
    renderResult("fixedResult",g.fixed);
    if(g.baseline&&g.fixed)setNotice("Recorded model runs. Select any case to inspect the before and after results.","ok");
    else setNotice("Incomplete pair. The missing run has not been counted as a measured result.");
  }
  function selectMode(mode){
    if(STATIC_MODE && mode==="live")return;
    if(mode===state.mode&&mode==="live")return;
    state.mode=mode;
    $("replayMode").setAttribute("aria-pressed",String(mode==="replay"));
    $("liveMode").setAttribute("aria-pressed",String(mode==="live"));
    $("replayPanel").hidden=mode!=="replay";
    $("livePanel").hidden=mode!=="live";
    if(mode==="replay"){
      selectPair();
      if(!state.rows.length)setNotice("No completed benchmark report is loaded. Run the evaluation, export its results, and refresh this page.");
    }else{
      $("caseMeta").textContent="LIVE LOCAL COMPARISON";
      $("questionText").textContent="Run a new synthetic timetable question.";
      $("expectedText").textContent="Custom questions are not automatically scored.";
      placeholder($("baselineResult"),"Ready for a baseline run");
      placeholder($("fixedResult"),"Ready for an improved run");
      if(state.selected?.question && !$("query").value)$("query").value=state.selected.question;
      setNotice(state.server?"A new comparison makes real local model calls and sends traces if Sentry is configured.":"Live runs require the loopback server. The static demo supports recorded replay only.",state.server?"":"error");
    }
    updateButtons();
  }
  function updateButtons(){
    $("runButton").disabled=!state.server||state.busy||!$("query").value.trim();
    $("useCase").disabled=state.busy||!state.selected?.question;
    $("reload").disabled=state.busy;
    $("liveMode").disabled=state.busy;
    $("replayMode").disabled=state.busy;
  }
  function aggregateMetric(title,baseline,fixed,render,caption){
    const card=el("article","panel metric-card");
    card.append(el("h3","",title));
    const max=Math.max(validNum(baseline)?baseline:0,validNum(fixed)?fixed:0,1);
    [["Baseline",baseline,false],["Improved",fixed,true]].forEach(([label,v,better])=>{
      const line=el("div","metric-value"+(better?" fixed-metric":""));
      line.append(el("span","",label),el("strong","",render(v)));
      const track=el("div","bar-track"),bar=el("div","bar"+(better?" better":""));
      bar.style.width=(validNum(v)?100*v/max:0)+"%";
      track.append(bar);card.append(line,track);
    });
    if(caption)card.append(el("p","metric-note",caption));
    return card;
  }
  function renderAggregate(report){
    const grid=$("metricGrid"), B=report.summary?.baseline||{}, F=report.summary?.fixed||report.summary?.improved||{}, P=report.summary?.paired||{};
    clear(grid);
    if(!state.rows.length||!report.summary){
      const e=el("div","metric-empty panel");
      e.append(el("strong","","No measured data yet"),el("p","","Aggregate results will populate after a completed report."));
      grid.append(e);
    }else{
      const correctness=r=>validNum(r.correct)&&validNum(r.runs)&&r.runs>0?r.correct/r.runs:null;
      const errorRate=r=>validNum(r.error_runs)&&validNum(r.runs)&&r.runs>0?r.error_runs/r.runs:null;
      const cov=r=>integer(r.usage_coverage)+"/"+integer(r.runs);
      grid.append(
        aggregateMetric("Correctness",correctness(B),correctness(F),n=>validNum(n)?(100*n).toFixed(1)+"%":"—","Baseline "+integer(B.correct)+"/"+integer(B.runs)+" · Improved "+integer(F.correct)+"/"+integer(F.runs)),
        aggregateMetric("Run error rate",errorRate(B),errorRate(F),n=>validNum(n)?(100*n).toFixed(1)+"%":"—","Operational errors (not semantic failures)."),
        aggregateMetric("Total measured tokens",B.total_tokens,F.total_tokens,integer,"Usage coverage: V1 "+cov(B)+" · V2 "+cov(F)),
        aggregateMetric("Median wall time",B.p50_wall_ms,F.p50_wall_ms,seconds,"p95: "+seconds(B.p95_wall_ms)+" · "+seconds(F.p95_wall_ms)),
        aggregateMetric("Model calls",B.total_model_calls,F.total_model_calls,integer,"Actual calls across measured runs."),
        aggregateMetric("Tool calls",B.total_tool_calls,F.total_tool_calls,integer,"Actual tool invocations across runs."),
        aggregateMetric("Input tokens",B.input_tokens,F.input_tokens,integer,"Model-reported usage, not estimates."),
        aggregateMetric("Output tokens",B.output_tokens,F.output_tokens,integer,"Model-reported token count.")
      );
    }
    $("modelLabel").textContent=report.model?"Recorded model: "+safe(report.model):"Model not recorded";
    $("dataVersion").textContent=report.run_id?"Run: "+safe(report.run_id):"Report loaded";
    $("pairCaption").textContent=validNum(P.pairs)?integer(P.pairs)+" matched pairs by fixture and seed.":"Cases are paired by fixture and seed.";
    clear($("pairedGrid"));
    [["Both correct",P.both_correct],["Only baseline",P.baseline_only_correct],["Only improved",P.fixed_only_correct],["Both incorrect",P.both_incorrect]].forEach(([lab,val])=>{
      const box=el("div");box.append(el("span","",lab),el("strong","",integer(val)));$("pairedGrid").append(box);
    });
    const tbody=$("tableRows");clear(tbody);
    state.rows.forEach(r=>{
      const tr=el("tr");
      tr.append(el("td","",string(r.case_id)),el("td","",safe(r.seed)),el("td","",canonical(r.variant)==="fixed"?"Improved":"Baseline"),el("td",r.correct===true?"yes":r.correct===false?"no":"muted",r.correct===true?"Yes":r.correct===false?"No":"—"),el("td","",statuses[r.status]||human(r.status)),el("td","",integer(tokens(r))),el("td","",seconds(r.wall_ms)));
      tbody.append(tr);
    });
    if(!state.rows.length){const tr=el("tr"),td=el("td","muted","Awaiting a real benchmark report.");td.colSpan=7;tr.append(td);tbody.append(tr);}
  }
  async function loadReport(){
    try{
      const resp=await fetch("results.json",{cache:"no-store"});
      if(!resp.ok)throw new Error("Report not found");
      const report=await resp.json();
      if(report.synthetic_data!==true || report.complete!==true || !Array.isArray(report.rows))throw new Error("Unexpected report format");
      state.report=report;
      state.rows=report.rows.filter(r=>r&&canonical(r.variant)&&typeof r.case_id==="string");
      state.pairs=groupPairs(state.rows);
      renderAggregate(report);
      const current=$("caseSelect").value, params=new URLSearchParams(location.search);
      clear($("caseSelect"));
      const preferred=state.pairs.find(p=>p.case_id===params.get("case")&&(params.get("seed")===null||String(p.seed)===params.get("seed")));
      const dramatic=state.pairs.find(p=>p.baseline?.correct===false && p.fixed?.correct===true);
      if(state.pairs.length){
        state.pairs.forEach(p=>{const opt=el("option","",p.case_id+(p.stratum?" · "+human(p.stratum):"")+" · "+safe(p.seed));opt.value=p.key;$("caseSelect").append(opt);});
        $("caseSelect").disabled=false;
        $("caseSelect").value=state.pairs.some(p=>p.key===current)?current:(preferred||dramatic||state.pairs[0]).key;
        selectPair();
      }else{
        $("caseSelect").append(el("option","","No measured rows"));
        $("caseSelect").disabled=true;selectPair();
        if(state.mode==="replay")setNotice("Report present, but no measured rows are available.");
      }
    }catch(e){
      if(state.mode==="replay")setNotice("No completed benchmark report is available yet.");
      // Keep the existing data on a transient refresh failure; never substitute fabricated rows.
    }
  }
  async function checkServer(){
    if(STATIC_MODE){
      state.server=false;$("serverState").textContent="Recorded replay";$("serverState").className="badge badge-offline";$("liveMode").hidden=true;$("livePanel").hidden=true;updateButtons();return;
    }
    try{
      const r=await fetch("api/status",{cache:"no-store"});
      if(!r.ok)throw new Error("Local server unavailable");
      const d=await r.json();
      state.server=d.local===true;
      $("serverState").textContent=state.server?"Local server available":"Recorded replay";
      $("serverState").className="badge "+(state.server?"badge-online":"badge-offline");
    }catch{
      state.server=false;$("serverState").textContent="Recorded replay";$("serverState").className="badge badge-offline";
    }
    updateButtons();
  }
  $("replayMode").addEventListener("click",()=>selectMode("replay"));
  $("liveMode").addEventListener("click",()=>selectMode("live"));
  $("caseSelect").addEventListener("change",selectPair);
  $("reload").addEventListener("click",loadReport);
  $("query").addEventListener("input",updateButtons);
  $("useCase").addEventListener("click",()=>{if(state.selected?.question)$("query").value=state.selected.question;updateButtons();});
  $("livePanel").addEventListener("submit",async event=>{
    event.preventDefault();
    const question=$("query").value.trim();
    if(!question||!state.server||state.busy)return;
    state.busy=true;updateButtons();$("query").readOnly=true;
    $("caseMeta").textContent="LIVE LOCAL RUN";
    $("questionText").textContent=question;
    $("expectedText").textContent="Live run: not independently scored";
    placeholder($("baselineResult"),"Running both agents…","Waiting for real baseline output");
    placeholder($("fixedResult"),"Awaiting comparison…","The improved agent runs after the baseline");
    setNotice("Running both implementations. A local inference can take some time. Keep this page open.");
    try{
      const r=await fetch("api/compare",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({question})});
      const d=await r.json();
      if(!r.ok)throw new Error(d.error||"Comparison failed");
      renderResult("baselineResult",d.baseline,true);
      renderResult("fixedResult",d.fixed,true);
      setNotice("Two live runs completed. They are shown separately from recorded benchmark totals; live custom questions are not graded.","ok");
    }catch(e){placeholder($("baselineResult"),"Comparison unavailable");placeholder($("fixedResult"),"Comparison unavailable");setNotice("Live comparison failed: "+e.message,"error");}
    finally{state.busy=false;$("query").readOnly=false;updateButtons();}
  });
  Promise.all([checkServer(),loadReport()]).then(()=>{
    if(new URLSearchParams(location.search).get("mode")==="live")selectMode("live");
  });
})();




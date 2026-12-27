/* Run with Node.js to test static replay control flow using a tiny mock DOM.
   This is an offline regression test, not a substitute for a browser visual QA. */
"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const root = path.resolve(__dirname,"..");
const html = fs.readFileSync(path.join(root,"docs","index.html"),"utf8");
const report = JSON.parse(fs.readFileSync(path.join(root,"docs","results.json"),"utf8"));
assert.match(html,/data-aftermidnight-mode="static"/);
const requests=[];
class Element {
  constructor(tag="div"){ this.tagName=tag; this.children=[]; this.listeners={}; this.dataset={}; this.style={}; this.attributes={}; this.textContent=""; this.value=""; }
  append(...nodes){ this.children.push(...nodes); }
  replaceChildren(...nodes){ this.children=nodes; }
  setAttribute(key,val){ this.attributes[key]=val; }
  addEventListener(event,fn){ this.listeners[event]=fn; }
}
const ids = Object.fromEntries([...html.matchAll(/\bid="([^"]+)"/g)].map(m=>[m[1],new Element()]));
const doc={documentElement:{dataset:{aftermidnightMode:"static"}},getElementById:id=>ids[id],createElement:tag=>new Element(tag)};
const text = el => [el.textContent,...el.children.map(n=>typeof n==="string"?n:text(n))].join(" ");
const context = {
  document:doc, location:{search:"?case=H20&seed=42&mode=live"}, URLSearchParams, console,
  fetch:async url=>{
    requests.push(url);
    if(url==="results.json")return {ok:true,json:async()=>report};
    throw Error("Static mode attempted a non-replay request: "+url);
  },
};
async function main(){
  vm.runInNewContext(fs.readFileSync(path.join(root,"docs","app.js"),"utf8"),context);
  await new Promise(resolve=>setImmediate(resolve));
  assert.deepEqual(requests,["results.json"]); // no API probes, even ?mode=live
  assert.equal(ids.serverState.textContent,"Recorded replay");
  assert.equal(ids.liveMode.hidden,true);
  assert.equal(ids.livePanel.hidden,true);
  assert.equal(ids.caseSelect.children.length,24);
  assert.match(ids.caseSelect.value,/H20/);
  assert.equal(ids.tableRows.children.length,48);
  assert.match(text(ids.baselineResult),/No service found/);
  assert.match(text(ids.fixedResult),/01:10/);
  assert.match(text(ids.fixedResult),/SAT_TN_2510/);
  assert.match(text(ids.metricGrid),/45\.8%/);
  assert.match(text(ids.metricGrid),/79\.2%/);
  // Even a synthetic event firing hidden controls cannot start live inference.
  ids.liveMode.listeners.click();
  ids.query.value="Only synthetic data";
  await ids.livePanel.listeners.submit({preventDefault(){}});
  assert.deepEqual(requests,["results.json"]);
  // Switching to another known pair and reloading stays entirely local/static.
  ids.caseSelect.value=ids.caseSelect.children.find(x=>x.value!==ids.caseSelect.value).value;
  ids.caseSelect.listeners.change();
  await ids.reload.listeners.click();
  assert.deepEqual(requests,["results.json","results.json"]);
  console.log("PASS: all 48 measured replay rows render, H20 deep link works, live mode disabled, only results.json requested.");
}
main().catch(e=>{console.error(e);process.exitCode=1;});

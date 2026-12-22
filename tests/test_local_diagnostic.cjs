const {test}=require("node:test"), assert=require("node:assert/strict"),fs=require("node:fs"),vm=require("node:vm");
const html=fs.readFileSync("index.html","utf8");
const code=html.match(/<script id="local-diagnostic-script">([\s\S]*?)<\/script>/)[1];
const keys=["qualified_count","push_ready_count","attempted_alerts","notifications_sent","push_provider_not_accepted"];
const slot={scheduled_elapsed_slots:10,observed_slots:9,completed_slots:8,noncompleted_slots:1,conflicting_completed_slots:0,unobserved_slots:1};
const gates={"族群方向未得到驗證":12,"五分鐘策略或當沖資格條件未全數通過":5};
const metrics=(...a)=>Object.fromEntries(keys.map((k,i)=>[k,a[i]||0]));
function raw(a=metrics(),date="2026-12-21"){
 return {policy:"R12/local-aggregate-diagnostics-v1",status:"AGGREGATE_DIAGNOSTIC_READY",date,history_integrity_review_required:false,
         ...slot,metrics:{...a,bars_missing_internal:3},metrics_known_completed_slots:Object.fromEntries(keys.map(k=>[k,8])),gate_counts:gates};
}
function nested(policy,a=metrics(),date="2026-12-21"){
 const v={diagnostic_date:date,integrity_review_required:false,slots:slot,notification:a,gate_occurrences:gates,
            bar_quality_occurrences:{bars_missing_internal:3}};
 return {policy,[policy==="R12.1/offline-paired-gates-v1"?"aggregate":"r12_audit"]:v};
}
function harness(now="2026-12-21T08:00:00Z"){
 const nodes={},docevents={},winevents={},calls=[];
 const ids=["file","status","summary","clear","date","completion","qualified","attempted","sent","ready-reject","sector","strategy","bars","sector-mixed","sector-meta","sector-quote","sector-check","independent-valid","independent-paths","independent-candidate","independent-overlap","research","conclusion"];
 for(const id of ids)nodes["local-diagnostic-"+id]={textContent:"",hidden:id==="summary",value:"",files:[],listeners:{},
    addEventListener(k,f){this.listeners[k]=f;}};
 const doc={hidden:false,getElementById:k=>nodes[k],addEventListener(k,f){docevents[k]=f}};
 const win={addEventListener(k,f){winevents[k]=f}};
 class FixedDate extends Date{constructor(...a){super(...(a.length?a:[now]));}static now(){return Date.parse(now);}}
 const no=(...a)=>{calls.push(a);throw Error("unexpected operation")};
 vm.runInNewContext(code,{document:doc,window:win,Date:FixedDate,Intl,fetch:no,XMLHttpRequest:no,
    Notification:{requestPermission:no},navigator:{sendBeacon:no,serviceWorker:{getRegistration:no}},
    localStorage:{setItem:no,getItem:no},sessionStorage:{setItem:no},indexedDB:{open:no}});
 const v=k=>nodes["local-diagnostic-"+k];
 const load=async x=>{const txt=typeof x==="string"?x:JSON.stringify(x);v("file").files=[{size:Buffer.byteLength(txt),text:async()=>txt}];await v("file").listeners.change();};
 const loadObject=async f=>{v("file").files=[f];return v("file").listeners.change();};
 const blocked=()=>{assert.equal(v("summary").hidden,true);assert.match(v("status").textContent,/無法確認|檔案過大/);assert.equal(v("qualified").textContent,"—")};
 return {v,load,loadObject,blocked,doc,docevents,winevents,calls};
}
test("local only panel is collapsible and on the home page, unchanged three tabs",()=>{
 const home=html.split('<main id="page-home"')[1].split("</main>")[0];
 assert.match(home,/<details class="notification-settings" id="local-scan-diagnostic">/);
 assert.match(home,/id="local-diagnostic-file" type="file"/);
 assert.match(home,/不上傳、不保存/);
 assert.match(html,/介面 V1\.08\.16/);
 assert.equal((html.match(/id="local-scan-diagnostic"/g)||[]).length,1);
});
test("R12 zero qualified explains upstream silence, not an iPhone test",async()=>{
 const h=harness();await h.load(raw());
 assert.equal(h.v("summary").hidden,false);assert.equal(h.v("completion").textContent,"80.00%（8/10）");
 assert.equal(h.v("qualified").textContent,"0");assert.equal(h.v("sector").textContent,"12");
 assert.match(h.v("conclusion").textContent,/未記錄正式合格訊號.*不能由此判定 iPhone/);
 assert.match(h.v("date").textContent,/今日報告，非即時/);assert.equal(h.calls.length,0);
});
test("audit formats R12.1 and R12.2 parse without performance or release claims",async()=>{
 const h=harness();
 for(const p of ["R12.1/offline-paired-gates-v1","R12.2/isolated-research-v1"]){
  await h.load(nested(p));
  assert.equal(h.v("summary").hidden,false);assert.equal(h.v("bars").textContent,"3");
  assert.match(h.v("conclusion").textContent,/未嘗試推播/);
 }assert.equal(h.calls.length,0);
});
test("separate stages: candidates, ready, attempted, service acceptance",async()=>{
 const h=harness();
 for(const [counts,pattern] of [
   [[3,0,0,0,0],/未準備發送/],[[3,2,0,0,0],/未記錄發送嘗試/],
   [[3,2,1,0,1],/推播服務未接受/],[[3,2,1,0,0],/原因仍需複核/],[[3,2,1,1,0],/實際 iPhone 顯示或已讀仍未確認/]]){
   await h.load(raw(metrics(...counts)));assert.match(h.v("conclusion").textContent,pattern);
 }
});
test("prior date not presented as today; Taiwan future and impossible date blocked",async()=>{
 const h=harness();await h.load(raw(metrics(),"2026-12-20"));assert.match(h.v("date").textContent,/較早報告，非今日狀態/);
 for(const day of ["2026-12-22","2026-02-30","bad"]){await h.load(raw(metrics(),day));h.blocked();}
});
test("missing metrics, partial R12, invalid slots and conflicting history fail closed",async()=>{
 const h=harness();
 for(const change of [
  r=>delete r.metrics.qualified_count,r=>r.metrics_known_completed_slots.qualified_count=7,r=>r.completed_slots=0,
  r=>r.observed_slots=11,r=>r.unobserved_slots=0,r=>r.scheduled_elapsed_slots=255,r=>r.conflicting_completed_slots=1,
  r=>r.history_integrity_review_required=true,r=>delete r.history_integrity_review_required]){
   const v=raw();change(v);await h.load(v);h.blocked();
 }
});
test("malformed or inconsistent stages clear previous report",async()=>{
 const h=harness();await h.load(raw());
 for(const a of [[0,1,0,0,0],[1,2,0,0,0],[1,0,1,0,0],[1,1,0,1,0],[1,1,1,1,1],[false,0,0,0,0],["1",0,0,0,0],[-1,0,0,0,0]]){
  const n=Object.fromEntries(keys.map((k,i)=>[k,a[i]]));await h.load(raw(n));h.blocked();
 }
 await h.load({"policy":"unknown"});h.blocked();await h.load("{bad");h.blocked();
});
test("missing optional counts remain unknown, not falsely zero",async()=>{
 const h=harness();const r=raw();delete r.gate_counts;delete r.metrics.bars_missing_internal;await h.load(r);
 assert.equal(h.v("summary").hidden,false);assert.equal(h.v("sector").textContent,"未提供");assert.equal(h.v("bars").textContent,"未提供");
});
test("oversized and unreadable file refused without reading",async()=>{
 const h=harness();let n=0;
 await h.loadObject({size:262145,text:async()=>{n++;return "{}"}});h.blocked();assert.equal(n,0);
 await h.loadObject({size:0,text:async()=>{n++;return "{}"}});h.blocked();assert.equal(n,0);
 await h.loadObject({size:3});h.blocked();
});
test("clear and page hide erase aggregate and abort pending read",async()=>{
 const h=harness();await h.load(raw());
 h.v("clear").listeners.click();assert.equal(h.v("summary").hidden,true);assert.equal(h.v("qualified").textContent,"—");
 let release;const pending=h.loadObject({size:100,text:()=>new Promise(r=>{release=r})});
 h.doc.hidden=true;h.docevents.visibilitychange();release(JSON.stringify(raw()));await pending;
 assert.equal(h.v("summary").hidden,true);assert.match(h.v("status").textContent,/離開前景/);
 h.doc.hidden=false;await h.load(raw());h.winevents.pagehide();assert.equal(h.v("summary").hidden,true);
});
test("a delayed old import cannot overwrite a newer one",async()=>{
 const h=harness();let finish;const pending=h.loadObject({size:200,text:()=>new Promise(r=>{finish=r})});
 await h.load(raw(metrics(2,1,0,0,0)));finish(JSON.stringify(raw()));await pending;
 assert.equal(h.v("qualified").textContent,"2");
});
test("unknown file fields and arbitrary text are never copied to DOM",async()=>{
 const h=harness(),r=raw();
 r.secret="PRIVATE_KEY_DO_NOT_DISPLAY";r.gate_counts={"<img src=x onerror=alert(1)>":6};
 await h.load(r);
 assert.equal(h.v("summary").hidden,false);assert.equal(h.v("sector").textContent,"未提供");
 for(const k of ["date","completion","conclusion","status","sector","strategy","bars"])
  assert.doesNotMatch(h.v(k).textContent,/PRIVATE_KEY|<img/);
 assert.equal(h.calls.length,0);
});

function r123(status="NO_AUTHORIZED_PAIRED_FORWARD_DATA"){
 const r=nested("R12.3/paired-forward-replay-v1");Object.assign(r,{status,promotion_allowed:false,deploy_allowed:false,push_allowed:false,
 real_paired_evaluated:status!=="NO_AUTHORIZED_PAIRED_FORWARD_DATA",performance_evaluated:status==="PAIRED_DESCRIPTIVE_ONLY",paired_replay:null});
 if(r.real_paired_evaluated)r.paired_replay={status,real_paired_evaluated:true,performance_evaluated:r.performance_evaluated,promotion_allowed:false};
 return r;
}
test("R12.3 no data correctly shows no backtest",async()=>{
 const h=harness();await h.load(r123());assert.equal(h.v("summary").hidden,false);
 assert.equal(h.v("research").textContent,"尚缺配對行情，未回測");assert.equal(h.calls.length,0);
});
test("R12.3 descriptive or incomplete outcomes never claim approval",async()=>{
 const h=harness();await h.load(r123("PAIRED_DESCRIPTIVE_ONLY"));
 assert.match(h.v("research").textContent,/未核准上線/);
 await h.load(r123("PAIRED_INPUT_INCOMPLETE_OR_NO_EVENTS"));
 assert.match(h.v("research").textContent,/未完成比較/);
});
test("R12.3 contradicting replay flags or approval fails closed",async()=>{
 const h=harness();
 for(const change of [r=>r.promotion_allowed=true,r=>r.performance_evaluated=true,r=>r.paired_replay={},r=>r.status="BLOCKED_INPUT"]){
  const r=r123();change(r);await h.load(r);h.blocked();assert.equal(h.v("research").textContent,"—");
 }
});

function detailed(){
 const r=raw();r.gate_count_rounds=r.completed_slots;
 r.gate_counts={...gates,"同業漲跌方向不一致或平盤":6,"族群無有效產業別或交易所":4,"同業即時行情未通過驗證":2};
 Object.assign(r.metrics,{independent_calls:20,independent_valid:18,independent_invalid:1,independent_unavailable:1,
 independent_path_evaluations:65,independent_candidates:7,independent_conflicts:2,
 independent_hit_paths:9,independent_hit_families:6,independent_overlap_paths:3});
 for(const k of Object.keys(r.metrics)) r.metrics_known_completed_slots[k]=r.completed_slots;
 return r;
}
test("sector detail separates direction, metadata and quote observations",async()=>{
 const h=harness();await h.load(detailed());
 assert.equal(h.v("sector-mixed").textContent,"6");assert.equal(h.v("sector-meta").textContent,"4");
 assert.equal(h.v("sector-quote").textContent,"2");assert.match(h.v("sector-check").textContent,/合計一致.*非逐股/);
 assert.match(html,/id="local-diagnostic-research-details"/);assert.equal(h.calls.length,0);
});
test("complete independent counters reconcile without implying trade or return",async()=>{
 const h=harness();await h.load(detailed());
 assert.equal(h.v("independent-valid").textContent,"18 / 20");
 assert.equal(h.v("independent-paths").textContent,"65");
 assert.equal(h.v("independent-candidate").textContent,"7 / 2");
 assert.equal(h.v("independent-overlap").textContent,"9 / 6 / 3");
 assert.equal(h.v("qualified").textContent,"0");assert.equal(h.calls.length,0);
});
test("unknown sector categories remain unknown, not zero",async()=>{
 const h=harness(),r=detailed();delete r.gate_counts["族群無有效產業別或交易所"];
 await h.load(r);assert.equal(h.v("sector-meta").textContent,"未提供");assert.match(h.v("sector-check").textContent,/未完整/);
 r.gate_count_rounds=7;await h.load(r);assert.equal(h.v("sector-mixed").textContent,"未提供");assert.equal(h.v("sector-quote").textContent,"未提供");
});
test("contradictory category subtotal is not used to attribute cause",async()=>{
 const h=harness(),r=detailed();r.gate_counts["同業漲跌方向不一致或平盤"]=9;
 await h.load(r);assert.equal(h.v("sector-mixed").textContent,"未提供");
 assert.match(h.v("sector-check").textContent,/合計不符/);assert.equal(h.v("sector").textContent,"12");
});
test("incomplete or inconsistent independent accounting not treated as valid",async()=>{
 const h=harness(),r=detailed();r.metrics.independent_valid=19;r.metrics.independent_overlap_paths=1;
 r.metrics_known_completed_slots.independent_candidates=7;
 await h.load(r);assert.equal(h.v("independent-valid").textContent,"未完整核對");
 assert.equal(h.v("independent-overlap").textContent,"未完整核對");assert.equal(h.v("independent-candidate").textContent,"未提供 / 2");
 assert.equal(h.v("summary").hidden,false);
});
test("nested audit uses six available path counts, no partial total",async()=>{
 const h=harness(),r=r123();const names=["bar_vwap_pullback","opening_range_breakout","range_mean_reversion","relative_volume_breakout","rolling_structure_breakout","trend_pullback_resume"];
 r.r12_audit.gate_occurrences=detailed().gate_counts;
 r.r12_audit.independent={calls:8,valid:7,invalid:1,unavailable:0,candidate_occurrences:2,conflicts:0,hit_paths:4,hit_families:3,overlap_paths:1,
 paths:Object.fromEntries(names.map(k=>[k,{evaluations:4}]))};
 await h.load(r);assert.equal(h.v("sector-mixed").textContent,"6");
 assert.equal(h.v("independent-paths").textContent,"24");assert.equal(h.v("independent-valid").textContent,"7 / 8");
 assert.equal(h.v("independent-overlap").textContent,"4 / 3 / 1");
 delete r.r12_audit.independent.paths[names[0]];await h.load(r);assert.equal(h.v("independent-paths").textContent,"未提供");
});
test("clear and pagehide remove additional private counters",async()=>{
 const h=harness();await h.load(detailed());h.winevents.pagehide();
 for(const k of ["sector-mixed","sector-meta","sector-quote","sector-check","independent-valid","independent-paths","independent-candidate","independent-overlap"])
  assert.equal(h.v(k).textContent,"—");
 assert.equal(h.calls.length,0);
});

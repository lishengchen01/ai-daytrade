export const LABELS = Object.freeze({
 qualified_read_only:"合成候選（非交易訊號）",no_candidates:"本次合成掃描無候選",
 authorization_blocked:"授權阻擋",outside_or_unverified_session:"盤外或交易日未核實",
 data_blocked:"資料阻擋",scan_unavailable:"掃描失敗",scan_stale:"訊號過期",
 unverified_candidates:"候選未驗證",not_connected:"尚未接通",clock_invalid:"時間異常",
 invalid_direction:"方向錯誤"
});
function validatePlan(p, candidates) {
 if(p===null)return null;
 if(!p || candidates.length!==1 || p.mode!=="synthetic-only" || p.order_allowed!==false || p.approved_lots!==0)throw Error("invalid plan");
 const c=candidates[0];
 if(p.signal_id!==c.signalId || p.expires_at!==c.expiresAt)throw Error("plan binding mismatch");
 if(p.status==="risk_or_account_blocked" || p.status==="common_quantity_blocked" || p.status==="conservative_rr_blocked"){
   if(p.research_lots!==0 || Object.keys(p).some(k=>k.endsWith("_cents")))throw Error("blocked plan contains prices");
   return {status:"blocked"};
 }
 if(p.status!=="research_preview" || p.direction!==(c.direction==="LONG_CONDITIONS"?"long":"short"))throw Error("invalid plan direction");
 const keys=["entry_low_cents","entry_high_cents","limit_cents","stop_cents","tp1_cents","tp2_cents","research_lots","exposure_cents","risk_cents","net_tp2_cents","net_rr_numerator","net_rr_denominator"];
 if(keys.some(k=>!Number.isSafeInteger(p[k])||p[k]<=0||p[k]>1e12))throw Error("invalid plan numeric");
 const {entry_low_cents:lo,entry_high_cents:hi,limit_cents:lim,stop_cents:stop,tp1_cents:t1,tp2_cents:t2}=p;
 if(lo>hi || !(p.direction==="long"?stop<lo&&lim===hi&&hi<t1&&t1<t2:t2<t1&&t1<lo&&lim===lo&&hi<stop) ||
    p.risk_cents>200000 || p.exposure_cents>20000000 || p.net_tp2_cents<2*p.risk_cents ||
    p.net_rr_numerator!==p.net_tp2_cents || p.net_rr_denominator!==p.risk_cents)throw Error("invalid plan geometry or risk");
 return Object.fromEntries([["status",p.status],...keys.map(k=>[k,p[k]])]);
}
const GUIDE_LABELS=Object.freeze({
 position_unverified:"持倉未核實；須本人核對",existing_protection_review:"已有保護單；不得重複設定或因訊號過期誤撤",
 pending_entry_review:"待成交委託；先核對成交與剩餘委託",odd_lot_review:"部分成交或非整張；不提供委託指引",
 closed_position:"合成持倉已結束",position_requires_review:"仍有持倉；須獨立核對保護單，不因訊號過期自動撤單",
 plan_unavailable:"沒有有效計畫"
});
function validateGuide(g,plan,candidates){
 if(g===null)return null;
 if(!g||g.mode!=="synthetic-only"||g.approved_lots!==0||g.order_allowed!==false)throw Error("invalid guide");
 if(Object.hasOwn(GUIDE_LABELS,g.state)){
   if(Object.keys(g).some(k=>!["mode","state","approved_lots","order_allowed"].includes(k)))throw Error("blocked guide has extra fields");
   return {state:g.state};
 }
 if(!["entry_example","protection_example"].includes(g.state)||plan?.status!=="research_preview"||candidates.length!==1)throw Error("guide without plan");
 const c=candidates[0], long=c.direction==="LONG_CONDITIONS";
 if(g.signal_id!==c.signalId||g.expires_at!==c.expiresAt||g.direction!==(long?"long":"short"))throw Error("guide binding");
 if(g.state==="entry_example"){
   if(g.entry_side!==(long?"buy":"sell")||g.reference_limit_cents!==plan.limit_cents)throw Error("entry mismatch");
   return {state:g.state,entry_side:g.entry_side,reference_limit_cents:g.reference_limit_cents};
 }
 if(g.exit_side!==(long?"sell":"buy")||g.stop_relation!==(long?"le":"ge")||g.profit_relation!==(long?"ge":"le")||
    g.stop_reference_cents!==plan.stop_cents||g.tp1_reference_cents!==plan.tp1_cents||g.tp2_reference_cents!==plan.tp2_cents||
    !Number.isSafeInteger(g.fixture_lots)||g.fixture_lots<=0||g.fixture_lots>plan.research_lots||g.fixture_shares!==g.fixture_lots*1000)throw Error("protection mismatch");
 return Object.fromEntries(["state","exit_side","stop_relation","profit_relation","stop_reference_cents","tp1_reference_cents","tp2_reference_cents","fixture_shares","fixture_lots"].map(k=>[k,g[k]]));
}
export function validate(x, direction) {
 if (!x || x.schema!=="daytrade-integration-lab-v1" || x.mode!=="synthetic-only" ||
    x.order_allowed!==false || x.approved_lots!==0 || x.plan_status!=="not_connected" ||
    !Object.hasOwn(LABELS,x.status) || !Array.isArray(x.candidates) || !["all","long","short"].includes(direction)) throw Error("invalid lab envelope");
 const as=Date.parse(x.as_of);
 if (!Number.isFinite(as)) throw Error("invalid clock");
 if ((x.status==="qualified_read_only") !== (x.candidates.length>0)) throw Error("inconsistent status");
 const seen=new Set();
 const items=x.candidates.map(c=>{
  const issued=Date.parse(c.issuedAt), expiry=Date.parse(c.expiresAt);
  if (!/^\d{4,6}$/.test(c.symbol) || typeof c.symbol!=="string" ||
      !["LONG_CONDITIONS","SHORT_CONDITIONS"].includes(c.direction) ||
      (direction!=="all" && c.direction!==(direction==="long"?"LONG_CONDITIONS":"SHORT_CONDITIONS")) ||
      c.approved_lots!==0 || c.order_allowed!==false || typeof c.signalId!=="string" ||
      seen.has(c.signalId) || !Number.isFinite(issued) || !Number.isFinite(expiry) ||
      expiry-issued!==90000 || issued>as || expiry<as) throw Error("invalid candidate");
  seen.add(c.signalId);
  return {symbol:c.symbol,direction:c.direction,remaining:expiry-as};
 });
 const plan=validatePlan(x.plan_preview,x.candidates);
 if(["authorization_blocked","data_blocked","scan_unavailable","outside_or_unverified_session"].includes(x.status)&&x.manual_guide!==null)throw Error("guide on blocked scan");
 return {status:x.status,items,plan,guide:validateGuide(x.manual_guide,plan,x.candidates)};
}
export function mount(doc, fetcher=fetch, now=()=>performance.now(), schedule=setTimeout, cancel=clearTimeout) {
 const el=id=>doc.getElementById(id);
 let generation=0,timer=null;
 function clear(message) {
  if(timer!==null){cancel(timer);timer=null;}
  el("candidates").replaceChildren();
  el("plan-fields").replaceChildren();
  el("guide-fields").replaceChildren();
  el("status").textContent=message;
  el("plan-status").textContent="尚未接入核准計畫；0 張，不可委託。";
  el("order-status").textContent="禁止產生可執行委託指引";
 }
 async function read(){
  const seq=++generation, start=now(), direction=el("trade-direction").value;
  clear("讀取合成結果中");
  try {
   const q=new URLSearchParams({direction,scenario:el("scenario").value});
   const r=await fetcher("/api/lab/candidates?"+q,{cache:"no-store",headers:{"X-Lab-Token":el("lab-token").value}});
   if(!r.ok)throw Error("transport blocked");
   const v=validate(await r.json(),direction);
   if(seq!==generation)return;
   const elapsed=now()-start;
   if(!Number.isFinite(elapsed)||elapsed<0)throw Error("clock error");
   if(v.items.some(x=>x.remaining<=elapsed)){clear("訊號過期");return;}
   clear(LABELS[v.status]);
   for(const item of v.items){
    const li=doc.createElement("li");
    li.textContent="合成 "+item.symbol+"｜"+(item.direction==="LONG_CONDITIONS"?"做多":"做空")+"｜0 張";
    el("candidates").append(li);
   }
   if(v.plan?.status==="research_preview"){
    const p=v.plan, money=n=>(n/100).toFixed(2);
    const rows=[
     ["合成進場區間",money(p.entry_low_cents)+"–"+money(p.entry_high_cents)],
     ["合成限價",money(p.limit_cents)],["合成停損 SL",money(p.stop_cents)],
     ["合成停利 TP1 / TP2",money(p.tp1_cents)+" / "+money(p.tp2_cents)],
     ["研究試算張數（不可下單）",String(p.research_lots)],["核准交易張數","0"],
     ["合成交易金額",money(p.exposure_cents)],["含成本合成預估虧損",money(p.risk_cents)],
     ["合成淨風險報酬比",(p.net_rr_numerator/p.net_rr_denominator).toFixed(2)]];
    el("plan-status").textContent="合成研究計畫；0 張核准，不可委託。";
    for(const [label,value] of rows){const dt=doc.createElement("dt"),dd=doc.createElement("dd");dt.textContent=label;dd.textContent=value;el("plan-fields").append(dt);el("plan-fields").append(dd);}
   }else if(v.plan?.status==="blocked"){el("plan-status").textContent="資金風控或帳戶資料不足；0 張，不可委託。";}
   const g=v.guide;
   if(g){
    let rows=[];
    const money=n=>(n/100).toFixed(2), side=s=>s==="buy"?"買進":"賣出", rel=s=>s==="le"?"≤":"≥";
    if(g.state==="entry_example"){
      el("order-status").textContent="合成進場教學；禁止產生可執行委託指引";
      rows=[["委託方向示意",side(g.entry_side)],["合成限價參考",money(g.reference_limit_cents)],["核准張數","0"],["委託有效性","須核對實際元大介面，不自動送單"]];
    }else if(g.state==="protection_example"){
      el("order-status").textContent="合成二擇一教學；禁止產生可執行委託指引";
      rows=[["合成已成交庫存",String(g.fixture_shares)+" 股"],["合成出場方向",side(g.exit_side)],["條件一：停損參考","成交價 "+rel(g.stop_relation)+" "+money(g.stop_reference_cents)],["條件二：停利參考","成交價 "+rel(g.profit_relation)+" "+money(g.tp1_reference_cents)+" 或 "+money(g.tp2_reference_cents)+"（僅選一個）"],["委託價與觸發價","分別核對；尚未驗證券商行為"],["核准張數","0"]];
    }else el("order-status").textContent=GUIDE_LABELS[g.state]+"；禁止產生可執行委託指引";
    for(const [label,value] of rows){const dt=doc.createElement("dt"),dd=doc.createElement("dd");dt.textContent=label;dd.textContent=value;el("guide-fields").append(dt);el("guide-fields").append(dd);}
   }
   if(v.items.length) timer=schedule(()=>{if(seq===generation){clear("訊號過期");if(["protection_example","existing_protection_review","pending_entry_review","odd_lot_review","position_requires_review"].includes(v.guide?.state))el("order-status").textContent="訊號已過期；須本人核對未成交委託、持倉及保護單，不自動撤單。";}},Math.min(...v.items.map(x=>x.remaining))-elapsed);
  }catch(e){if(seq===generation)clear("連線或驗證失敗；不可交易");}
 }
 const invalidate=()=>{++generation;clear("請重新讀取合成結果");};
 el("trade-direction").addEventListener("change",invalidate);
 el("scenario").addEventListener("change",invalidate);
 el("lab-token").addEventListener("input",invalidate);
 el("trade-scan").addEventListener("click",read);
 return {read};
}
if(typeof document!=="undefined")mount(document);

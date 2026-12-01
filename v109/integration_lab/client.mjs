export const LABELS = Object.freeze({
 qualified_read_only:"合成候選（非交易訊號）",no_candidates:"本次合成掃描無候選",
 authorization_blocked:"授權阻擋",outside_or_unverified_session:"盤外或交易日未核實",
 data_blocked:"資料阻擋",scan_unavailable:"掃描失敗",scan_stale:"訊號過期",
 unverified_candidates:"候選未驗證",not_connected:"尚未接通",clock_invalid:"時間異常",
 invalid_direction:"方向錯誤"
});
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
 return {status:x.status,items};
}
export function mount(doc, fetcher=fetch, now=()=>performance.now(), schedule=setTimeout, cancel=clearTimeout) {
 const el=id=>doc.getElementById(id);
 let generation=0,timer=null;
 function clear(message) {
  if(timer!==null){cancel(timer);timer=null;}
  el("candidates").replaceChildren();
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
   if(v.items.length) timer=schedule(()=>{if(seq===generation)clear("訊號過期");},Math.min(...v.items.map(x=>x.remaining))-elapsed);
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

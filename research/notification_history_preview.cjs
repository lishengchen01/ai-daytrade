'use strict';
// Offline synthetic preview only. Never imported by the PWA or worker.
const LIVE_MS=90000, MAX_HISTORY_MS=7*86400000;
function previewHistory(fixtures, now, enabled=false){
  if(enabled!==true||!Number.isSafeInteger(now)||!Array.isArray(fixtures))return [];
  const unique=new Map();
  for(const row of fixtures){
    if(!row||row.synthetic!==true||typeof row.symbol!=='string'||!/^DEMO-[0-9]{2}$/.test(row.symbol)||
       !['LONG_CONDITIONS','SHORT_CONDITIONS'].includes(row.direction)||
       !['A','B'].includes(row.profile)||!Number.isSafeInteger(row.issued)||
       row.displayRequested!==true)continue;
    const age=now-row.issued;
    if(age<LIVE_MS||age>=MAX_HISTORY_MS)continue;
    const key=[row.symbol,row.direction,row.issued,row.profile].join(':');
    unique.set(key,{symbol:row.symbol,name:'合成測試股票',direction:row.direction,
      issued:row.issued,profile:row.profile,displayState:'本機顯示請求成功',
      state:'已過期',actionable:false,synthetic:true});
  }
  return [...unique.values()].sort((a,b)=>b.issued-a.issued);
}
// Independent exchange-policy scenario, synthetic only. No production permission.
const HISTORY_FIELDS=new Set(["symbol","name","direction","issued","profile","displayState"]);
function previewHistoryScoped(fixtures,now,policy){
  if(!Number.isSafeInteger(now)||!Array.isArray(fixtures)||policy?.synthetic!==true||
     policy?.ownerLocal!==true||!policy.markets||typeof policy.markets!=="object")return [];
  const unique=new Map();
  for(const row of fixtures){
    if(!row||!["TWSE","TPEx"].includes(row.market))continue;
    const p=policy.markets[row.market];
    if(p?.syntheticApproval!==true||!Number.isSafeInteger(p.maxAgeMs)||p.maxAgeMs<=LIVE_MS||
       !Array.isArray(p.fields)||!p.fields.length||p.fields.some(f=>!HISTORY_FIELDS.has(f)))continue;
    const full=previewHistory([row],now,true)[0];
    if(!full||now-row.issued>=Math.min(MAX_HISTORY_MS,p.maxAgeMs))continue;
    const projected={synthetic:true,state:"已過期",actionable:false};
    for(const f of p.fields)projected[f]=full[f];
    const key=[row.market,row.symbol,row.direction,row.issued,row.profile].join(":");
    unique.set(key,{issued:row.issued,projected});
  }
  return [...unique.values()].sort((a,b)=>b.issued-a.issued).map(v=>v.projected);
}
module.exports={previewHistory,previewHistoryScoped,LIVE_MS,MAX_HISTORY_MS};

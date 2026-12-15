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
module.exports={previewHistory,LIVE_MS,MAX_HISTORY_MS};

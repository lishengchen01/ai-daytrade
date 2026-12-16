const C='daytrade-v10810';self.addEventListener('install',e=>e.waitUntil(caches.open(C).then(c=>c.addAll(['./','./index.html','./extra.js','./dashboard.js','./monitor.js','./intraday-v106.js','./notifier-v1061.js','./push-v1071.js','./manifest.webmanifest','./icon-192.png','./icon-512.png'])).then(()=>self.skipWaiting())));self.addEventListener('activate',e=>e.waitUntil(caches.keys().then(ks=>Promise.all(ks.filter(k=>k.startsWith('daytrade-')&&k!==C).map(k=>caches.delete(k)))).then(()=>self.clients.claim())));self.addEventListener('fetch',e=>{let u=new URL(e.request.url);if(e.request.method==='GET'&&u.origin===location.origin&&!u.pathname.endsWith('/quotes.json'))e.respondWith(fetch(e.request).catch(()=>caches.match(e.request)));});
// Prepared for VERIFIED private Web Push transport only. No subscription/backend exists yet.
// Technical daily counters only: no payload, symbol, direction, or signal timestamp.
function recordNotificationDisplay(test){
  if(typeof indexedDB==="undefined")return Promise.resolve();
  return new Promise(resolve=>{
    let db;
    const done=()=>{if(db)db.close();resolve();};
    try{
      const day=n=>new Intl.DateTimeFormat("sv-SE",{timeZone:"Asia/Taipei",year:"numeric",month:"2-digit",day:"2-digit"}).format(new Date(n));
      const today=day(Date.now()),floor=day(Date.now()-6*86400000);
      const req=indexedDB.open("ai-daytrade-notification-ops-v1",1);
      req.onupgradeneeded=()=>req.result.createObjectStore("days",{keyPath:"day"});
      req.onerror=req.onblocked=done;
      req.onsuccess=()=>{
        db=req.result;
        try{
          const tx=db.transaction("days","readwrite"), store=tx.objectStore("days");
          tx.oncomplete=tx.onerror=tx.onabort=done;
          const q=store.get(today);
          q.onsuccess=()=>{
            const v=q.result||{};
            const count=x=>Number.isSafeInteger(x)&&x>=0&&x<Number.MAX_SAFE_INTEGER?x:0;
            store.put({day:today,strategy:count(v.strategy)+(test?0:1),test:count(v.test)+(test?1:0)});
          };
          const cursor=store.openCursor();
          cursor.onsuccess=()=>{const c=cursor.result;if(!c)return;
            if(typeof c.key!=="string"||c.key<floor||c.key>today)c.delete();c.continue();};
        }catch(_){done();}
      };
    }catch(_){done();}
  });
}
// Transient candidate details only. No disk, cache, URL or database writes.
let liveSignals=[];
let clickContext=null;
let displayPending=new Map();
function pruneLive(){
  const now=Date.now();
  liveSignals=liveSignals.filter(r=>r.issued<=now&&now-r.issued<90000);
  if(clickContext&&clickContext.until<=now)clickContext=null;
  return liveSignals;
}
function rememberLive(payload,time){
  if(time>Date.now()||Date.now()-time>=90000)return;
  pruneLive();
  const row={symbol:payload.symbol,direction:payload.direction,issued:time,profile:payload.strategyProfile==="B"?"B":"A"};
  liveSignals=liveSignals.filter(r=>!(r.symbol===row.symbol&&r.direction===row.direction));
  liveSignals.push({...row,tag:'daytrade-real-'+payload.signalId});
  liveSignals=liveSignals.slice(-20);
  // Workers can be suspended; prune again before every response.
  if(typeof setTimeout==="function")setTimeout(pruneLive,Math.max(0,time+90000-Date.now()));
}
self.addEventListener("message",event=>{
  if(!event.data||event.data.type!=="daytrade-live-query-v1")return;
  const source=event.source;
  if(!source||source.type!=="window"||typeof source.url!=="string"||!source.url.startsWith(self.registration.scope)||typeof source.postMessage!=="function")return;
  const rows=pruneLive().map(({tag,...row})=>row);
  const reply={type:"daytrade-live-result-v1",rows};
  if(event.data.clicked===true){
    const match=clickContext&&clickContext.tag&&liveSignals.find(r=>r.tag===clickContext.tag);
    reply.clickState=match?"matched":clickContext?.state||"unavailable";
    if(reply.clickState==="matched"&&!match)reply.clickState="unavailable";
    if(match){const {tag,...row}=match;reply.clickedRow=row;}
  }
  source.postMessage(reply);
});
// Tell visible pages to refresh counts and query transient memory; no private details.
async function notifyDisplayChanged(early=false){
  try{
    if(!self.clients||typeof self.clients.matchAll!=="function")return;
    const windows=await self.clients.matchAll({type:"window",includeUncontrolled:false});
    for(const w of windows)if(typeof w.url==="string"&&w.url.startsWith(self.registration.scope)&&typeof w.postMessage==="function"){
      try{
        if(early){if(w.visibilityState==="visible")w.postMessage({type:"daytrade-live-result-v1",rows:pruneLive().map(({tag,...row})=>row)});}
        else w.postMessage({type:"daytrade-notification-changed-v1"});
      }catch(_){}
    }
  }catch(_){}
}
self.addEventListener('push', event => {
  let payload;
  try { payload = event.data && event.data.json(); } catch (_) { return; }
  if (!payload || payload.schema !== 'daytrade-push-v1') return;
  const test = payload.type === 'connection-test' && payload.test === true;
  const verified = payload.type === 'strategy-signal' && payload.verified === true &&
    payload.sample === false && /^[0-9]{4,6}$/.test(payload.symbol || '') &&
    ['LONG_CONDITIONS','SHORT_CONDITIONS'].includes(payload.direction);
  if (!test && !verified) return;
  const time = Date.parse(payload.issuedAt);
  if (!Number.isFinite(time) || time > Date.now() + 10000 ||
      (test ? Date.now() - time > 120000 : Date.now() - time >= 90000) || (!test && time > Date.now())) return;
  const balanced = payload.strategyProfile === 'B';
  if (!test && payload.strategyProfile !== undefined && !balanced) return;
  const title = test ? '智慧當沖｜B版介面連線測試' :
    payload.symbol + '｜' + (payload.direction === 'LONG_CONDITIONS' ? '做多候選' : '做空候選');
  const body = test ? 'B級標籤介面已載入；這是私人連線測試，並非交易訊號或B級策略啟用證明。' :
    (balanced ? 'B級平衡版｜' : '') + '真實資料條件檢查通過。90秒效期，請複核風控；非下單指令。';
  const tag=test?'daytrade-remote-test':'daytrade-real-'+payload.signalId;
  const shown=self.registration.showNotification(title, {
    body, icon: './icon-192.png', badge: './icon-192.png',
    tag,
    data: {url: self.registration.scope}
  }).then(()=>{if(!test)rememberLive(payload,time);return true;},()=>false);
  if(!test)displayPending.set(tag,shown);
  event.waitUntil(shown.then(async ok=>{
    if(!test&&displayPending.get(tag)===shown)displayPending.delete(tag);
    if(!ok)return;
    // Deliver transient rows first; IndexedDB counters must not delay cards.
    if(!test)await notifyDisplayChanged(true);
    await recordNotificationDisplay(test);
    await notifyDisplayChanged();
  }).catch(()=>{}));
});
self.addEventListener('notificationclick', event => {
  event.notification.close();
  // Generic route only: no symbol, direction, timestamp or signal ID in URL.
  const tag=event.notification.tag;
  event.waitUntil((async()=>{
    const pending=displayPending.get(tag);
    if(pending)await pending;
    pruneLive();
    const matched=liveSignals.find(r=>r.tag===tag);
    // No reconstruction from OS notification title, tag or body.
    clickContext=matched?{tag,state:"matched",until:matched.issued+90000}:
      {state:tag==="daytrade-remote-test"?"test":"unavailable",until:Date.now()+15000};
    if(typeof setTimeout==="function")setTimeout(pruneLive,Math.max(0,clickContext.until-Date.now()));
    const windows=await self.clients.matchAll({type:'window',includeUncontrolled:true});
    const scope = self.registration.scope;
    const route = scope + '#notifications';
    for (const w of windows) {
      if (w.url.startsWith(scope) && 'focus' in w) {
        try {
          const focused = await w.focus();
          const target = focused || w;
          // Navigate to the generic fragment when possible: a warm window may
          // still be starting or controlled by an older worker and miss a message.
          if (typeof target.navigate === 'function') {
            try { if (await target.navigate(route)) return; } catch (_) {}
          }
          if (typeof target.postMessage === 'function') {
            target.postMessage({type:'daytrade-open-notifications-v1'});
            return;
          }
        } catch (_) { /* fall back to generic app route */ }
      }
    }
    return self.clients.openWindow ? self.clients.openWindow(route) : undefined;
  })());
});

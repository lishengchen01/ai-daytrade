const C='daytrade-v10816';self.addEventListener('install',e=>e.waitUntil(caches.open(C).then(c=>c.addAll(['./','./index.html','./extra.js','./dashboard.js','./monitor.js','./intraday-v106.js','./notifier-v1061.js','./push-v1071.js','./manifest.webmanifest','./icon-192.png','./icon-512.png'])).then(()=>self.skipWaiting())));self.addEventListener('activate',e=>e.waitUntil(caches.keys().then(ks=>Promise.all(ks.filter(k=>k.startsWith('daytrade-')&&k!==C).map(k=>caches.delete(k)))).then(()=>self.clients.claim())));self.addEventListener('fetch',e=>{let u=new URL(e.request.url);if(e.request.method==='GET'&&u.origin===location.origin&&!u.pathname.endsWith('/quotes.json'))e.respondWith(fetch(e.request).catch(()=>caches.match(e.request)));});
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
// A bounded, volatile handoff keeps the event alive briefly on platforms that
// honor waitUntil. It never extends the original signal lifetime or writes data.
const HANDOFF_MS=15000;
let pushHolds=new Map(),clickSerial=0;
function handoff(until){
  let finish=()=>{},promise=Promise.resolve();
  const duration=Math.min(HANDOFF_MS,until-Date.now());
  if(duration>0&&typeof setTimeout==="function"){
    promise=new Promise(resolve=>{
      let timer;
      finish=()=>{if(timer!==undefined&&typeof clearTimeout==="function")clearTimeout(timer);resolve();};
      timer=setTimeout(finish,duration);
    });
  }
  return {promise,finish};
}
function releaseClick(){
  if(clickContext?.hold)clickContext.hold.finish();
  clickContext=null;
}
function pruneLive(){
  const now=Date.now();
  liveSignals=liveSignals.filter(r=>r.issued<=now&&now-r.issued<90000);
  if(clickContext&&clickContext.until<=now)releaseClick();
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
  if(!event.data||!["daytrade-live-query-v1","daytrade-live-ack-v1"].includes(event.data.type))return;
  const source=event.source;
  if(!source||source.type!=="window"||typeof source.url!=="string"||!source.url.startsWith(self.registration.scope)||typeof source.postMessage!=="function")return;
  pruneLive();
  if(event.data.type==="daytrade-live-ack-v1"){
    if(clickContext?.ticket===event.data.ticket&&typeof source.id==="string"&&
       clickContext.replyClient===source.id&&liveSignals.some(r=>r.tag===clickContext.tag)){
      clickContext.hold?.finish();
      pushHolds.get(clickContext.tag)?.finish();
    }
    return;
  }
  const rows=liveSignals.map(({tag,...row})=>row);
  const reply={type:"daytrade-live-result-v1",rows};
  if(event.data.clicked===true){
    const match=clickContext&&clickContext.tag&&liveSignals.find(r=>r.tag===clickContext.tag);
    reply.clickState=match?"matched":clickContext?.state||"unavailable";
    if(reply.clickState==="matched"&&!match)reply.clickState="unavailable";
    // Display text from the notification the owner actually opened, not a
    // reconstructed signal. No timestamp/price/validity is inferred.
    if(!match&&clickContext?.preview&&clickContext.clientId===source.id&&typeof source.id==="string"){
      reply.clickedNotice={...clickContext.preview,until:clickContext.until};
    }
    if(match){
      const {tag,...row}=match;reply.clickedRow=row;
      if(typeof source.id==="string"&&clickContext.ticket!==undefined){
        clickContext.replyClient=source.id;reply.clickTicket=clickContext.ticket;
      }
    }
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
  let pushHold;
  const shown=self.registration.showNotification(title, {
    body, icon: './icon-192.png', badge: './icon-192.png',
    tag,
    data: {url: self.registration.scope}
  }).then(()=>{
    if(!test){
      rememberLive(payload,time);
      if(liveSignals.some(r=>r.tag===tag)){
        pushHolds.get(tag)?.finish();
        pushHold=handoff(time+90000);pushHolds.set(tag,pushHold);
      }
    }
    return true;
  },()=>false);
  if(!test)displayPending.set(tag,shown);
  event.waitUntil(shown.then(async ok=>{
    if(!test&&displayPending.get(tag)===shown)displayPending.delete(tag);
    if(!ok)return;
    // Deliver transient rows first; IndexedDB counters must not delay cards.
    if(!test)await notifyDisplayChanged(true);
    await recordNotificationDisplay(test);
    await notifyDisplayChanged();
    if(pushHold){
      await pushHold.promise;
      if(pushHolds.get(tag)===pushHold)pushHolds.delete(tag);
    }
  }).catch(()=>{pushHold?.finish();if(pushHolds.get(tag)===pushHold)pushHolds.delete(tag);}));
});
// Read only the existing OS-visible text on an explicit click. Never inspect
// stored notification lists, reconstruct an active row, or add data to the OS
// notification. Unknown/old timestamps are deliberately not treated as valid.
function clickedText(n){
  if(!n||n.data?.url!==self.registration.scope||typeof n.tag!=="string")return null;
  const title=n.title;
  if(typeof title!=="string")return null;
  if(n.tag==="daytrade-remote-test"&&title==="智慧當沖｜B版介面連線測試")return {title};
  if(n.tag==="daytrade-local-test-v1061"&&n.data.test===true&&title==="智慧當沖｜手機通知測試")return {title};
  if(!n.tag.startsWith("daytrade-real-")||!/^\d{4,6}｜做[多空]候選$/.test(title))return null;
  const expected="真實資料條件檢查通過。90秒效期，請複核風控；非下單指令。";
  return n.body===expected||n.body==="B級平衡版｜"+expected?{title,body:n.body}:null;
}
self.addEventListener('notificationclick', event => {
  const preview=clickedText(event.notification);
  event.notification.close();
  // Generic route only: no symbol, direction, timestamp or signal ID in URL.
  const tag=event.notification.tag;
  event.waitUntil((async()=>{
    const pending=displayPending.get(tag);
    if(pending)await pending;
    pruneLive();
    const matched=liveSignals.find(r=>r.tag===tag);
    // Never reconstruct a live row from OS notification title, tag or body.
    releaseClick();
    const until=matched?matched.issued+90000:Date.now()+15000;
    const hold=(matched||preview)?handoff(until):null;
    clickContext=matched?{tag,state:"matched",until:matched.issued+90000,ticket:++clickSerial,hold}:
      {state:tag==="daytrade-remote-test"||tag==="daytrade-local-test-v1061"?"test":"unavailable",until,preview,hold};
    const context=clickContext;
    // Send only a generic ready notice after the chosen window is known. A
    // cold page may have queried before openWindow returned its client ID.
    function bindPreview(client){
      if(clickContext!==context||!context.preview||typeof client?.id!=="string"||
         typeof client.url!=="string"||!client.url.startsWith(self.registration.scope))return;
      context.clientId=client.id;
      try{client.postMessage({type:"daytrade-click-preview-ready-v1"});}catch(_){}
    }
    if(typeof setTimeout==="function")setTimeout(pruneLive,Math.max(0,clickContext.until-Date.now()));
    try {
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
            try { const navigated=await target.navigate(route);if(navigated){bindPreview(navigated);return;} } catch (_) {}
          }
          if (typeof target.postMessage === 'function') {
            bindPreview(target);
            target.postMessage({type:'daytrade-open-notifications-v1'});
            return;
          }
        } catch (_) { /* fall back to generic app route */ }
      }
    }
    if(self.clients.openWindow){const target=await self.clients.openWindow(route);bindPreview(target);return target;}
    } finally { if(hold)await hold.promise; }
  })());
});



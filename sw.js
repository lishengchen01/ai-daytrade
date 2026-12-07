const C='daytrade-v10732';self.addEventListener('install',e=>e.waitUntil(caches.open(C).then(c=>c.addAll(['./','./index.html','./extra.js','./dashboard.js','./monitor.js','./intraday-v106.js','./notifier-v1061.js','./push-v1071.js','./manifest.webmanifest','./icon-192.png','./icon-512.png'])).then(()=>self.skipWaiting())));self.addEventListener('activate',e=>e.waitUntil(caches.keys().then(ks=>Promise.all(ks.filter(k=>k.startsWith('daytrade-')&&k!==C).map(k=>caches.delete(k)))).then(()=>self.clients.claim())));self.addEventListener('fetch',e=>{let u=new URL(e.request.url);if(e.request.method==='GET'&&u.origin===location.origin&&!u.pathname.endsWith('/quotes.json'))e.respondWith(fetch(e.request).catch(()=>caches.match(e.request)));});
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
      Date.now() - time > 120000) return;
  const balanced = payload.strategyProfile === 'B';
  if (!test && payload.strategyProfile !== undefined && !balanced) return;
  const title = test ? '智慧當沖｜B版介面連線測試' :
    (balanced ? '智慧當沖｜B級平衡版' : '智慧當沖｜') + (payload.direction === 'LONG_CONDITIONS' ? '做多條件候選' : '做空條件候選');
  const body = test ? 'B級標籤介面已載入；這是私人連線測試，並非交易訊號或B級策略啟用證明。' :
    payload.symbol + '：真實資料條件檢查通過。請開啟 APP 複核風控與當沖資格；非下單指令。';
  event.waitUntil(self.registration.showNotification(title, {
    body, icon: './icon-192.png', badge: './icon-192.png',
    tag: test ? 'daytrade-remote-test' : 'daytrade-real-' + payload.signalId,
    data: {url: self.registration.scope}
  }).then(()=>recordNotificationDisplay(test)).catch(()=>{}));
});
self.addEventListener('notificationclick', event => {
  event.notification.close();
  event.waitUntil(self.clients.matchAll({type:'window', includeUncontrolled:true}).then(windows => {
    const scope = self.registration.scope;
    for (const w of windows) {
      if (w.url.startsWith(scope) && 'focus' in w) return w.focus();
    }
    return self.clients.openWindow ? self.clients.openWindow(scope) : undefined;
  }));
});

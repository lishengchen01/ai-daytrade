const {test}=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const now=Date.parse('2026-12-04T02:00:00Z');
class FixedDate extends Date{static now(){return now}}
function run(p){const handlers={},shown=[];vm.runInNewContext(fs.readFileSync('sw.js','utf8'),{Date:FixedDate,self:{addEventListener:(k,f)=>handlers[k]=f,registration:{scope:'https://example.invalid/',showNotification:(t,o)=>{shown.push({t,o});return Promise.resolve()}}}});handlers.push({data:{json:()=>p},waitUntil:()=>{}});return shown}
const a={schema:'daytrade-push-v1',type:'strategy-signal',verified:true,sample:false,symbol:'9999',direction:'LONG_CONDITIONS',signalId:'2026-12-04:9999:LONG_CONDITIONS',issuedAt:new Date(now-1000).toISOString()};
test('legacy A, B long and short labels',()=>{assert.equal(run(a)[0].t,'9999｜做多候選');assert.equal(run({...a,strategyProfile:'B'})[0].t,'9999｜做多候選');assert.match(run({...a,strategyProfile:'B'})[0].o.body,/B級平衡版/);assert.equal(run({...a,strategyProfile:'B',direction:'SHORT_CONDITIONS'})[0].t,'9999｜做空候選');});
test('C and sample never displayed as verified signals',()=>{assert.equal(run({...a,strategyProfile:'C'}).length,0);assert.equal(run({...a,type:'strategy-observation',strategyProfile:'C'}).length,0);assert.equal(run({...a,sample:true}).length,0);});
test('phone proof is explicitly only connection test',()=>{const p=run({schema:a.schema,type:'connection-test',test:true,issuedAt:a.issuedAt})[0];assert.match(p.t,/B版介面連線測試/);assert.match(p.o.body,/並非交易訊號或B級策略啟用證明/);});

test('strategy freshness remains within original 90 seconds',()=>{assert.equal(run({...a,issuedAt:new Date(now-90001).toISOString()}).length,0);assert.equal(run({...a,issuedAt:new Date(now+1).toISOString()}).length,0);assert.equal(run({...a,issuedAt:new Date(now-89999).toISOString()}).length,1);});
test('live query is scope-limited, memory-only and expires without a timer',async()=>{
 let clock=now;class Clock extends Date{static now(){return clock}}
 const handlers={},shown=[],received=[];let pending;
 vm.runInNewContext(fs.readFileSync('sw.js','utf8'),{Date:Clock,self:{addEventListener:(k,f)=>handlers[k]=f,registration:{scope:'https://example.invalid/app/',showNotification:(t,o)=>{shown.push(t);return Promise.resolve()}}}});
 handlers.push({data:{json:()=>a},waitUntil:v=>{pending=v}});await pending;
 const query=url=>handlers.message({data:{type:'daytrade-live-query-v1'},source:{type:'window',url,postMessage:v=>received.push(JSON.parse(JSON.stringify(v)))}});
 query('https://example.invalid/other/');assert.equal(received.length,0);
 query('https://example.invalid/app/');assert.deepEqual(received[0].rows,[{symbol:'9999',direction:'LONG_CONDITIONS',issued:now-1000,profile:'A'}]);
 clock=now+89000;query('https://example.invalid/app/');assert.deepEqual(received[1].rows,[]);
});

test('notification click routes warm and cold starts without private URL or message data',async()=>{
 const handlers={},messages=[],urls=[];let focused=0,closed=0,windows=[];
 const self={addEventListener:(k,f)=>handlers[k]=f,registration:{scope:'https://example.invalid/app/'},clients:{matchAll:async()=>windows,openWindow:async u=>{urls.push(u)}}};
 vm.runInNewContext(fs.readFileSync('sw.js','utf8'),{self,Date:FixedDate});
 const click=async()=>{let p;handlers.notificationclick({notification:{tag:'daytrade-real-private-9999',close(){closed++}},waitUntil:v=>{p=v}});await p};
 windows=[{url:'https://example.invalid/other/',focus(){throw Error('wrong client')}},{url:self.registration.scope,async focus(){focused++;return this},postMessage(v){messages.push(JSON.parse(JSON.stringify(v)))}}];
 await click();assert.equal(focused,1);assert.deepEqual(messages,[{type:'daytrade-open-notifications-v1'}]);assert.equal(urls.length,0);
 windows=[];await click();assert.deepEqual(urls,['https://example.invalid/app/#notifications']);assert.equal(closed,2);
});
test('exact 90 second boundary rejects strategy notification',()=>assert.equal(run({...a,issuedAt:new Date(now-90000).toISOString()}).length,0));

test('successful notification refreshes controlled pages without signal details',async()=>{
 const handlers={},messages=[];let pending,fail=false;
 const self={addEventListener:(k,f)=>handlers[k]=f,registration:{scope:'https://example.invalid/app/',showNotification(){return fail?Promise.reject(Error('failure')):Promise.resolve()}},clients:{matchAll:async()=>[{url:'https://example.invalid/app/',postMessage:m=>messages.push(JSON.parse(JSON.stringify(m)))},{url:'https://example.invalid/other/',postMessage(){throw Error('wrong scope')}}]}};
 vm.runInNewContext(fs.readFileSync('sw.js','utf8'),{Date:FixedDate,self});
 const send=async()=>{handlers.push({data:{json:()=>a},waitUntil:v=>{pending=v}});await pending};
 await send();assert.deepEqual(messages,[{type:'daytrade-notification-changed-v1'}]);fail=true;await send();assert.equal(messages.length,1);
});

test('warm notification click uses generic fragment even if page is not listening',async()=>{
 const handlers={},routes=[],messages=[];let pending;
 const scope='https://example.invalid/app/';
 const w={url:scope,async focus(){return this},async navigate(u){routes.push(u);return this},postMessage(m){messages.push(m)}};
 const self={registration:{scope},addEventListener:(k,f)=>handlers[k]=f,clients:{matchAll:async()=>[w]}};
 vm.runInNewContext(fs.readFileSync('sw.js','utf8'),{self,Date:FixedDate});
 handlers.notificationclick({notification:{close(){}},waitUntil:v=>{pending=v}});await pending;
 assert.deepEqual(routes,[scope+'#notifications']);assert.equal(messages.length,0);
});

test('recent click matches only a still-valid in-memory notification, never reconstructs expired tag',async()=>{
 let clock=now;class Clock extends Date{static now(){return clock}}
 const handlers={},received=[],scope='https://example.invalid/app/';let pending;
 const self={addEventListener:(k,f)=>handlers[k]=f,registration:{scope,showNotification:()=>Promise.resolve()},clients:{matchAll:async()=>[],openWindow:async()=>{}}};
 vm.runInNewContext(fs.readFileSync('sw.js','utf8'),{Date:Clock,self});
 handlers.push({data:{json:()=>a},waitUntil:v=>pending=v});await pending;
 const click=async tag=>{handlers.notificationclick({notification:{tag,close(){}},waitUntil:v=>pending=v});await pending;};
 const query=()=>{handlers.message({data:{type:'daytrade-live-query-v1',clicked:true},source:{type:'window',url:scope,postMessage:m=>received.push(JSON.parse(JSON.stringify(m)))}});return received.at(-1);};
 await click('daytrade-real-'+a.signalId);let r=query();assert.equal(r.clickState,'matched');assert.equal(r.clickedRow.symbol,a.symbol);assert.equal('tag' in r.clickedRow,false);
 await click('daytrade-real-unrelated');r=query();assert.equal(r.clickState,'unavailable');assert.equal(r.clickedRow,undefined);assert.equal(r.rows.length,1);
 clock=now+89000;await click('daytrade-real-'+a.signalId);r=query();assert.equal(r.clickState,'unavailable');assert.deepEqual(r.rows,[]);
});
test('visible page receives valid transient rows before technical counter completion',async()=>{
 const handlers={},messages=[];let pending;
 const scope='https://example.invalid/app/';
 const self={registration:{scope,showNotification:async()=>{}},addEventListener:(k,f)=>handlers[k]=f,clients:{matchAll:async()=>[{url:scope,visibilityState:'visible',postMessage:m=>messages.push(JSON.parse(JSON.stringify(m)))}]}};
 vm.runInNewContext(fs.readFileSync('sw.js','utf8'),{Date:FixedDate,self});
 handlers.push({data:{json:()=>a},waitUntil:v=>pending=v});await pending;
 assert.equal(messages[0].type,'daytrade-live-result-v1');assert.equal(messages[0].rows[0].symbol,a.symbol);assert.equal('tag' in messages[0].rows[0],false);
 assert.deepEqual(messages[1],{type:'daytrade-notification-changed-v1'});
});

test('push and click event handoff stay alive until page confirms the matched row',async()=>{
 const handlers={},received=[],timers=new Map(),scope='https://example.invalid/app/';let seq=0,pushDone=false,clickDone=false;
 const worker={registration:{scope,showNotification:async()=>{}},addEventListener:(k,f)=>handlers[k]=f,
 clients:{matchAll:async()=>[],openWindow:async url=>{assert.equal(url,scope+'#notifications')}}};
 vm.runInNewContext(fs.readFileSync('sw.js','utf8'),{self:worker,Date:FixedDate,
 setTimeout(f,ms){timers.set(++seq,{f,ms});return seq},clearTimeout(id){timers.delete(id)}});
 handlers.push({data:{json:()=>a},waitUntil:p=>p.then(()=>{pushDone=true})});
 await new Promise(r=>setImmediate(r));assert.equal(pushDone,false);assert.ok([...timers.values()].some(t=>t.ms===15000));
 handlers.notificationclick({notification:{tag:'daytrade-real-'+a.signalId,close(){}},waitUntil:p=>p.then(()=>{clickDone=true})});
 await new Promise(r=>setImmediate(r));assert.equal(clickDone,false);
 const source={type:'window',id:'owner-app',url:scope,postMessage:m=>received.push(JSON.parse(JSON.stringify(m)))};
 handlers.message({source,data:{type:'daytrade-live-query-v1',clicked:true}});
 const reply=received.at(-1);assert.equal(reply.clickState,'matched');assert.equal(reply.clickedRow.symbol,a.symbol);assert.ok(Number.isSafeInteger(reply.clickTicket));
 handlers.message({source:{...source,id:'another-window'},data:{type:'daytrade-live-ack-v1',ticket:reply.clickTicket}});
 handlers.message({source,data:{type:'daytrade-live-ack-v1',ticket:reply.clickTicket+1}});
 await new Promise(r=>setImmediate(r));assert.equal(clickDone,false);assert.equal(pushDone,false);
 handlers.message({source,data:{type:'daytrade-live-ack-v1',ticket:reply.clickTicket}});
 await new Promise(r=>setImmediate(r));assert.equal(clickDone,true);assert.equal(pushDone,true);
});

test('handoff is bounded by the original expiry and never creates a fresh or expired row',async()=>{
 let clock=now;class Clock extends Date{static now(){return clock}}
 const handlers={},received=[],timers=new Map(),scope='https://example.invalid/app/';let seq=0,done=false;
 const self={registration:{scope,showNotification:async()=>{}},addEventListener:(k,f)=>handlers[k]=f,clients:{matchAll:async()=>[],openWindow:async()=>{}}};
 vm.runInNewContext(fs.readFileSync('sw.js','utf8'),{self,Date:Clock,setTimeout(f,ms){timers.set(++seq,{f,ms});return seq},clearTimeout(id){timers.delete(id)}});
 handlers.push({data:{json:()=>({...a,issuedAt:new Date(now-88000).toISOString()})},waitUntil:p=>p.then(()=>{done=true})});
 await new Promise(r=>setImmediate(r));assert.equal(done,false);assert.ok([...timers.values()].every(t=>t.ms<=2000));
 clock=now+2000;for(const t of [...timers.values()])t.f();
 await new Promise(r=>setImmediate(r));assert.equal(done,true);
 let clicked;handlers.notificationclick({notification:{tag:'daytrade-real-'+a.signalId,close(){}},waitUntil:p=>clicked=p});await clicked;
 handlers.message({source:{type:'window',id:'owner-app',url:scope,postMessage:m=>received.push(JSON.parse(JSON.stringify(m)))},data:{type:'daytrade-live-query-v1',clicked:true}});
 assert.equal(received.at(-1).clickState,'unavailable');assert.deepEqual(received.at(-1).rows,[]);assert.equal(received.at(-1).clickTicket,undefined);
});


test('cold click previews only the OS-visible text, not an active signal; no new notification storage',async()=>{
 const original=run({...a,strategyProfile:'B'})[0],scope='https://example.invalid/';
 assert.deepEqual(Object.keys(original.o.data),['url']);
 const handlers={},received=[],ready=[],timers=[],routes=[];let clock=now;
 class Clock extends Date{static now(){return clock}}
 const source={type:'window',id:'owner',url:scope,postMessage:m=>received.push(JSON.parse(JSON.stringify(m)))};
 const worker={registration:{scope},addEventListener:(k,f)=>handlers[k]=f,clients:{matchAll:async()=>[],openWindow:async u=>{routes.push(u);return {...source,url:u,postMessage:m=>ready.push(m)}}}};
 vm.runInNewContext(fs.readFileSync('sw.js','utf8'),{self:worker,Date:Clock,setTimeout(f,ms){timers.push({f,ms});return timers.length},clearTimeout(){}});
 const notification={title:original.t,...original.o,close(){}};
 handlers.notificationclick({notification,waitUntil:()=>{}});
 await new Promise(r=>setImmediate(r));
 assert.deepEqual(routes,[scope+'#notifications']);assert.equal(ready[0].type,'daytrade-click-preview-ready-v1');
 const query=(s=source,clicked=true)=>{handlers.message({source:s,data:{type:'daytrade-live-query-v1',clicked}});return received.at(-1)};
 let result=query();assert.equal(result.clickState,'unavailable');assert.deepEqual(result.rows,[]);assert.equal(result.clickedRow,undefined);
 assert.deepEqual(result.clickedNotice,{title:original.t,body:original.o.body,until:now+15000});
 assert.equal(query({...source,id:'wrong-window'}).clickedNotice,undefined);
 assert.equal(query(source,false).clickedNotice,undefined);
 clock=now+15000;assert.equal(query().clickedNotice,undefined);
 assert.ok(timers.every(x=>x.ms<=15000));
 // Do not reconstruct a prior row or accept arbitrary title/body/tag.
 for(const changed of [{title:'9999｜做多候選 <script>'},{body:'forged'},{data:{url:scope+'other'}},{tag:'unrelated'}]){
  handlers.notificationclick({notification:{...notification,...changed},waitUntil:()=>{}});
  await new Promise(r=>setImmediate(r));assert.equal(query().clickedNotice,undefined);
 }
});
test('local test click preview is separate from real signals',async()=>{
 const scope='https://example.invalid/',handlers={},received=[],source={type:'window',id:'owner',url:scope,postMessage:m=>received.push(m)};
 const worker={registration:{scope},addEventListener:(k,f)=>handlers[k]=f,clients:{matchAll:async()=>[],openWindow:async()=>source}};
 vm.runInNewContext(fs.readFileSync('sw.js','utf8'),{self:worker,Date:FixedDate});
 let p;handlers.notificationclick({notification:{title:'智慧當沖｜手機通知測試',data:{url:scope,test:true},tag:'daytrade-local-test-v1061',close(){}},waitUntil:v=>p=v});await p;
 handlers.message({source,data:{type:'daytrade-live-query-v1',clicked:true}});
 assert.equal(received.at(-1).clickedNotice.title,'智慧當沖｜手機通知測試');assert.equal(received.at(-1).clickState,'test');assert.equal(received.at(-1).rows.length,0);
});

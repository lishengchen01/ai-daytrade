const {test}=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const html=fs.readFileSync('index.html','utf8'),sw=fs.readFileSync('sw.js','utf8');
const code=html.match(/<script id="app-pages-script">([\s\S]*?)<\/script>/)[1];
test('three separate pages, original controls stay on home',()=>{
 const home=html.split('<main id="page-home"')[1].split('</main>')[0],etf=html.split('<main id="page-etf"')[1].split('</main>')[0],hist=html.split('<main id="page-history"')[1].split('</main>')[0];
 for(const id of ['automatic-notifications','plan-preview','system-health','push1071'])assert.ok(home.includes('id="'+id+'"'));
 assert.match(etf,/00631L/);assert.match(etf,/00632R/);assert.match(etf,/待接通/);assert.match(hist,/不保存股票代號/);
 const nodes={};for(const p of ['home','etf','history'])for(const suffix of ['', '-button'])nodes['page-'+p+suffix]={hidden:p!=='home',addEventListener(k,f){this.click=f},setAttribute(k,v){this[k]=v}};
 nodes['history-output']={};nodes['history-refresh']={addEventListener(k,f){this.click=f}};
 vm.runInNewContext(code,{document:{getElementById:id=>nodes[id]},window:{scrollTo(){}}});
 nodes['page-etf-button'].click();assert.equal(nodes['page-home'].hidden,true);assert.equal(nodes['page-etf'].hidden,false);
 nodes['page-history-button'].click();assert.equal(nodes['page-etf'].hidden,true);assert.equal(nodes['page-history'].hidden,false);
 assert.match(nodes['history-output'].textContent,/不支援/);
 nodes['page-home-button'].click();assert.equal(nodes['page-home'].hidden,false);assert.equal(nodes['page-history'].hidden,true);
});
test('worker records only operational day and counts, after display success',async()=>{
 const now=Date.parse('2026-12-07T01:36:00Z');class FixedDate extends Date{static now(){return now}}
 let rows=new Map([['2026-11-20',{day:'2026-11-20',strategy:1,test:0}]]),shown=0,handlers={},failDisplay=false;
 const indexedDB={open(){
  const req={};queueMicrotask(()=>{req.result={close(){},transaction(){
   const tx={objectStore(){return {get(k){const q={};queueMicrotask(()=>{q.result=rows.get(k);q.onsuccess()});return q},put(v){rows.set(v.day,v)},openCursor(){const q={};const keys=[...rows.keys()];let i=0;const next=()=>queueMicrotask(()=>{const key=keys[i++];q.result=key===undefined?null:{key,delete(){rows.delete(key)},continue:next};q.onsuccess();if(!q.result)queueMicrotask(()=>tx.oncomplete())});next();return q}}}};return tx}};req.onsuccess()});return req}};
 vm.runInNewContext(sw,{Date:FixedDate,Intl,indexedDB,self:{addEventListener:(k,f)=>handlers[k]=f,registration:{scope:'https://example.invalid/',showNotification(){shown++;return failDisplay?Promise.reject(Error('failure')):Promise.resolve()}}}});
 const real={schema:'daytrade-push-v1',type:'strategy-signal',verified:true,sample:false,symbol:'9999',direction:'LONG_CONDITIONS',signalId:'2026-12-07:9999:LONG_CONDITIONS',issuedAt:new Date(now-1000).toISOString()};
 const run=async p=>{let promise;handlers.push({data:{json:()=>p},waitUntil:v=>{promise=v}});await promise};
 await run(real);await run({...real,direction:'SHORT_CONDITIONS'});await run({schema:real.schema,type:'connection-test',test:true,issuedAt:real.issuedAt});await run({...real,sample:true});
 failDisplay=true;await run(real);
 assert.equal(shown,4);assert.deepEqual([...rows.keys()],['2026-12-07']);assert.deepEqual(JSON.parse(JSON.stringify(rows.get('2026-12-07'))),{day:'2026-12-07',strategy:2,test:1});
 assert.doesNotMatch(JSON.stringify([...rows]),/9999|LONG_CONDITIONS|SHORT_CONDITIONS|issuedAt|signalId/);
});

test('active detail view displays only unexpired validated rows and clears on hiding',()=>{
 const code=html.match(/<script id="live-notification-script">([\s\S]*?)<\/script>/)[1];
 const now=Date.parse('2026-12-07T01:36:00Z');class FixedDate extends Date{static now(){return now}}
 const nodes={};for(const id of ['page-history','live-notification-output','page-history-button','history-refresh','page-home-button','page-etf-button'])nodes[id]={hidden:false,textContent:'',addEventListener(k,f){this[k]=f}};
 const handlers={},worker={postMessage(){}},sw={controller:worker,addEventListener(k,f){handlers[k]=f}};
 const doc={hidden:false,getElementById:id=>nodes[id],addEventListener(k,f){handlers[k]=f}};
 let expiry;
 vm.runInNewContext(code,{document:doc,navigator:{serviceWorker:sw},window:{addEventListener(){}},Date:FixedDate,Intl,setInterval(){},setTimeout(f){expiry=f;return 1},clearTimeout(){}});
 const row={symbol:'9999',direction:'SHORT_CONDITIONS',profile:'B',issued:now-1000};
 handlers.message({source:worker,data:{type:'daytrade-live-result-v1',rows:[row,{...row,symbol:'8888',issued:now-90000}]}});
 assert.match(nodes['live-notification-output'].textContent,/9999｜做空候選/);
 assert.doesNotMatch(nodes['live-notification-output'].textContent,/8888/);
 expiry();assert.match(nodes['live-notification-output'].textContent,/目前無/);
 doc.hidden=true;handlers.message({source:worker,data:{type:'daytrade-live-result-v1',rows:[row]}});assert.match(nodes['live-notification-output'].textContent,/目前無/);
});

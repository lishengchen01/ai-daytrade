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

test('active cards show verified fields, direction color, public name, expiry and generic routes',async()=>{
 const code=html.match(/<script id="live-notification-script">([\s\S]*?)<\/script>/)[1];
 let now=Date.parse('2026-12-10T01:13:00Z');class FixedDate extends Date{static now(){return now}}
 function node(){return {hidden:false,children:[],_text:'',className:'',get textContent(){return this._text+this.children.map(c=>c.textContent).join(' ')},set textContent(v){this._text=v;this.children=[]},append(...c){this.children.push(...c)},addEventListener(k,f){this[k]=f}}}
 const nodes={};for(const id of ['page-history','live-notification-output','page-history-button','history-refresh','page-home-button','page-etf-button','notice-active','notice-detail','notice-permission','notice-worker','notice-refresh','notice-click','foreground-notice','foreground-notice-text','foreground-notice-open','foreground-notice-meta','home-signal-status'])nodes[id]=node();
 nodes['page-history'].hidden=true;nodes['foreground-notice'].hidden=true;
 const handlers={},queries=[],worker={postMessage(v){queries.push(v)}},sw={controller:worker,addEventListener(k,f){handlers[k]=f}};
 const doc={hidden:false,getElementById:id=>nodes[id],createElement:node,addEventListener(k,f){handlers[k]=f}};
 const button=nodes['page-history-button'];let opened=0,clickHandler;
 button.addEventListener=(k,f)=>{clickHandler=f};
 button.click=()=>{opened++;nodes['page-history'].hidden=false;clickHandler()};
 let expiry,tick,fetches=[],cleared;
 const location={hash:'#notifications',pathname:'/app/',search:''};
 vm.runInNewContext(code,{document:doc,navigator:{serviceWorker:sw},location,history:{replaceState(a,b,c){cleared=c;location.hash=''}},window:{addEventListener(){}},fetch:async(u,o)=>{fetches.push([u,o.credentials]);return {ok:true,json:async()=>({rows:[{symbol:'9999',name:'公開名稱'},{symbol:'8888',name:'另一名稱'}]})}},Date:FixedDate,Intl,setInterval(f){tick=f},setTimeout(f){expiry=f;return 1},clearTimeout(){}});
 assert.equal(opened,1);assert.equal(cleared,'/app/');
 await new Promise(resolve=>setImmediate(resolve));
 const row={symbol:'9999',direction:'SHORT_CONDITIONS',profile:'B',issued:now-1000};
 const send=(rows,source=worker)=>handlers.message({source,data:{type:'daytrade-live-result-v1',rows}});
 send([row,{...row,symbol:'8888',issued:now-90000}]);
 const out=nodes['live-notification-output'];
 assert.equal(nodes["notice-active"].textContent,"1 筆");assert.equal(nodes["notice-detail"].textContent,"可讀取（90秒內）");assert.equal(nodes["notice-worker"].textContent,"本機程式已回應");
 assert.match(out.textContent,/9999 公開名稱/);assert.match(out.textContent,/9999｜做空候選/);
 assert.match(out.textContent,/B級平衡版/);assert.match(out.textContent,/89 秒/);assert.match(out.textContent,/尚未接通/);
 assert.match(out.textContent,/有效至（台灣時間）/);
 now+=5000;tick();assert.match(out.textContent,/84 秒/);now-=5000;tick();
 assert.match(out.children[0].children[2].className,/plan-sell/);assert.doesNotMatch(out.textContent,/8888/);
 // Worker restart / empty memory must not erase an already-read valid card.
 handlers.message({source:worker,data:{type:"daytrade-live-result-v1",rows:[row],clickState:"matched",clickedRow:row,clickTicket:17}});assert.match(out.textContent,/最近點擊已核對/);assert.match(nodes["notice-click"].textContent,/已核對/);assert.equal(queries.at(-1).type,"daytrade-live-ack-v1");assert.equal(queries.at(-1).ticket,17);
 handlers.message({source:worker,data:{type:"daytrade-live-result-v1",rows:[row],clickState:"unavailable"}});assert.doesNotMatch(out.textContent,/最近點擊已核對/);assert.match(nodes["notice-click"].textContent,/無法核對/);
 send([]);assert.match(out.textContent,/9999｜做空候選/);assert.equal(nodes["notice-active"].textContent,"1 筆");
 send([{...row,direction:'LONG_CONDITIONS',issued:now}]);assert.match(out.children[0].children[2].className,/plan-buy/);
 assert.match(out.children[0].className,/signal-long/);assert.equal(nodes["notice-active"].textContent,"2 筆");
 send([{...row,symbol:'8888'}],{});assert.doesNotMatch(out.textContent,/8888/);
 now+=90000;expiry();assert.match(out.textContent,/目前無/);assert.doesNotMatch(out.textContent,/9999/);now-=90000;
 nodes['page-history'].hidden=true;
 handlers.message({source:{},data:{type:'daytrade-open-notifications-v1'}});assert.equal(opened,1);
 handlers.message({source:worker,data:{type:'daytrade-open-notifications-v1'}});assert.equal(opened,2);
 assert.deepEqual(fetches,[['./quotes.json','omit']]);
 assert.ok(queries.every(q=>q.type==='daytrade-live-query-v1'&&Object.keys(q).every(k=>['type','clicked'].includes(k))||q.type==='daytrade-live-ack-v1'&&Object.keys(q).every(k=>['type','ticket'].includes(k))));
 send([row]);assert.match(out.textContent,/9999/);doc.hidden=true;send([row]);assert.match(out.textContent,/目前無/);
 doc.hidden=false;send([]);assert.doesNotMatch(out.textContent,/9999/);now+=89000;send([row]);assert.match(out.textContent,/目前無/);assert.equal(nodes["notice-active"].textContent,"0 筆");
 nodes["notice-refresh"].click();expiry();assert.equal(nodes["notice-active"].textContent,"尚未確認");assert.equal(nodes["notice-worker"].textContent,"未收到回應");
 const before=queries.length;handlers.message({source:worker,data:{type:"daytrade-notification-changed-v1"}});assert.equal(queries.length,before+1);
 // A push arriving while the owner is using another foreground tab remains readable.
 now-=89000;nodes['page-history'].hidden=true;nodes['page-home-button'].click();
 send([row]);assert.doesNotMatch(out.textContent,/9999/);
 assert.equal(nodes['foreground-notice'].hidden,false);assert.match(nodes['foreground-notice-text'].textContent,/9999 公開名稱｜做空候選｜B級平衡版/);assert.match(nodes['foreground-notice-meta'].textContent,/剩餘 89 秒/);assert.equal(nodes['home-signal-status'].textContent,'目前有效候選 1 筆');
 nodes['foreground-notice-open'].click();assert.equal(nodes['foreground-notice'].hidden,true);assert.equal(nodes['foreground-notice-text'].textContent,'');assert.equal(nodes['foreground-notice-meta'].textContent,'');
 send([]);assert.match(out.textContent,/9999｜做空候選/);
 // Tab switching does not extend original issuance expiry.
 nodes['page-history'].hidden=true;nodes['page-etf-button'].click();
 now+=89000;expiry();assert.equal(nodes['foreground-notice'].hidden,true);assert.equal(nodes['foreground-notice-text'].textContent,'');assert.equal(nodes['foreground-notice-meta'].textContent,'');assert.equal(nodes['home-signal-status'].textContent,'目前無可讀取的有效通知');
 nodes['page-history'].hidden=false;nodes['page-history-button'].click();
 send([]);assert.doesNotMatch(out.textContent,/9999/);
 // Background transition still clears all volatile details.
 now-=89000;send([row]);nodes['page-history'].hidden=true;nodes['page-home-button'].click();
 doc.hidden=true;handlers.visibilitychange();assert.equal(nodes['foreground-notice'].hidden,true);assert.equal(nodes['foreground-notice-text'].textContent,'');doc.hidden=false;handlers.visibilitychange();
 nodes['page-history'].hidden=false;nodes['page-history-button'].click();send([]);
 assert.doesNotMatch(out.textContent,/9999/);
});

test("notification center distinguishes today’s local count from unavailable storage",async()=>{
 const now=Date.parse('2026-12-11T03:40:00Z');class Clock extends Date{static now(){return now}}
 const nodes={};for(const id of ['page-home','page-etf','page-history','page-home-button','page-etf-button','page-history-button','history-output','history-refresh','notice-refresh','notice-today'])nodes[id]={hidden:true,addEventListener(k,f){this[k]=f},setAttribute(){}};
 const rows=[{day:'2026-12-10',strategy:3,test:0},{day:'2026-12-11',strategy:1,test:2}];
 let fail=false;
 const indexedDB={open(){const req={};queueMicrotask(()=>{if(fail){req.onerror();return;}req.result={close(){},transaction(){const tx={objectStore(){return {openCursor(){let i=0;const q={};const next=()=>queueMicrotask(()=>{q.result=i<rows.length?{value:rows[i++],continue:next}:null;q.onsuccess();if(!q.result)queueMicrotask(()=>tx.oncomplete());});next();return q;}}}};return tx;}};req.onsuccess();});return req;}};
 vm.runInNewContext(code,{document:{getElementById:id=>nodes[id]},window:{scrollTo(){}},indexedDB,Date:Clock,Intl});
 nodes['page-history-button'].click();await new Promise(r=>setImmediate(r));
 assert.equal(nodes['notice-today'].textContent,'1 次');assert.match(nodes['history-output'].textContent,/連線測試 2 次/);
 fail=true;nodes['notice-refresh'].click();await new Promise(r=>setImmediate(r));assert.equal(nodes['notice-today'].textContent,'無法確認');
});

test('notification details precede diagnostics and historical details remain explicitly unavailable',()=>{
 const hist=html.split('<main id="page-history"')[1].split('</main>')[0];
 assert.ok(hist.indexOf('id="live-notification"')<hist.indexOf('id="notification-center"'));
 assert.match(hist,/個別歷史通知明細：富果已確認本人使用及基本方案；交易所保存欄位與期限待確認，目前暫不保存/);
 const script=html.match(/<script id="live-notification-script">([\s\S]*?)<\/script>/)[1];
 assert.doesNotMatch(script,/localStorage|sessionStorage|indexedDB|caches\./);
});


test('OS click text preview is separate from valid cards, bounded and cleared on hide',()=>{
 const script=html.match(/<script id="live-notification-script">([\s\S]*?)<\/script>/)[1];
 let clock=Date.parse('2026-12-17T01:00:00Z');class Clock extends Date{static now(){return clock}}
 function node(){return {hidden:false,children:[],_text:'',get textContent(){return this._text+this.children.map(c=>c.textContent).join(' ')},set textContent(v){this._text=v;this.children=[]},append(...c){this.children.push(...c)},addEventListener(k,f){this[k]=f}}}
 const nodes=new Map(),get=id=>{if(!nodes.has(id))nodes.set(id,node());return nodes.get(id)};
 const listeners={},requests=[],timers=new Map();let serial=0;
 const worker={postMessage:m=>requests.push(m)},sw={controller:worker,addEventListener(k,f){listeners[k]=f}};
 const doc={hidden:false,getElementById:get,createElement:node,addEventListener(k,f){listeners[k]=f}};
 const button=get('page-history-button');button.addEventListener=(k,f)=>{button.handler=f};button.click=()=>{get('page-history').hidden=false;button.handler()};
 const location={hash:'#notifications',pathname:'/app/',search:''};
 vm.runInNewContext(script,{document:doc,navigator:{serviceWorker:sw},window:{addEventListener(){}},location,history:{replaceState(){location.hash=''}},Date:Clock,Intl,setInterval(){},setTimeout(f,ms){timers.set(++serial,{f,ms});return serial},clearTimeout(id){timers.delete(id)}});
 const send=(p,source=worker)=>listeners.message({source,data:{type:'daytrade-live-result-v1',rows:[],clickState:'unavailable',clickedNotice:p}});
 const p={title:'9999｜做空候選',body:'B級平衡版｜真實資料條件檢查通過。90秒效期，請複核風控；非下單指令。',until:clock+15000};
 send(p,{});assert.doesNotMatch(get('notice-click-preview').textContent,/9999/);
 send({...p,until:clock+15001});assert.doesNotMatch(get('notice-click-preview').textContent,/9999/);
 send(p);assert.match(get('notice-click-preview').textContent,/9999｜做空候選/);assert.match(get('notice-click-preview').textContent,/不是目前有效訊號/);assert.match(get('notice-click-preview').textContent,/B級平衡版/);
 assert.equal(get('notice-active').textContent,'0 筆');assert.doesNotMatch(get('live-notification-output').textContent,/9999/);
 assert.equal(get('notice-click-preview').hidden,false);
 clock+=15000;for(const t of [...timers.values()])t.f();
 assert.equal(get('notice-click-preview').hidden,true);assert.equal(get('notice-click-preview').textContent,'');
 send({...p,until:clock+1000});assert.equal(get('notice-click-preview').hidden,false);
 doc.hidden=true;listeners.visibilitychange();assert.equal(get('notice-click-preview').hidden,true);
});


test('new attack-defense panel explicitly uses unavailable plan values, never fabricated prices',()=>{
 const plan=html.split('id="plan-preview"')[1].split('</section>')[0];
 assert.ok(plan.includes('<details class="plan-reference"><summary>展開攻防欄位（待接通）</summary>'));assert.match(plan,/計畫尚未接通/);assert.match(plan,/未取得已驗證計畫/);
 for(const label of ['第二停利','第一停利','追價上限','觸發價','停損 / 失效價','即時價格','淨風險報酬比','核准交易張數','含成本風險估算'])assert.ok(plan.includes(label));
 assert.equal([...plan.matchAll(/<dd(?: class="[^"]+")?>—<\/dd>/g)].length,5);
 assert.doesNotMatch(plan,/46\.15|47\.75|49\.00/);assert.match(plan,/突破及回測/);assert.match(plan,/待接通/);
 const script=html.match(/<script id="live-notification-script">([\s\S]*?)<\/script>/)[1];
 assert.doesNotMatch(script,/plan-ladder|plan-preview|localStorage|sessionStorage|indexedDB/);
 assert.match(html,/每股 100 元（含）/);assert.match(html,/公開首頁不顯示私人掃描器即時狀態/);
});


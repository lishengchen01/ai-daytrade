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

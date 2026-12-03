const {test}=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const now=Date.parse('2026-12-04T02:00:00Z');
class FixedDate extends Date{static now(){return now}}
function run(p){const handlers={},shown=[];vm.runInNewContext(fs.readFileSync('sw.js','utf8'),{Date:FixedDate,self:{addEventListener:(k,f)=>handlers[k]=f,registration:{scope:'https://example.invalid/',showNotification:(t,o)=>{shown.push({t,o});return Promise.resolve()}}}});handlers.push({data:{json:()=>p},waitUntil:()=>{}});return shown}
const a={schema:'daytrade-push-v1',type:'strategy-signal',verified:true,sample:false,symbol:'9999',direction:'LONG_CONDITIONS',signalId:'2026-12-04:9999:LONG_CONDITIONS',issuedAt:new Date(now-1000).toISOString()};
test('legacy A, B long and short labels',()=>{assert.match(run(a)[0].t,/做多條件候選/);assert.match(run({...a,strategyProfile:'B'})[0].t,/B級平衡版做多/);assert.match(run({...a,strategyProfile:'B',direction:'SHORT_CONDITIONS'})[0].t,/B級平衡版做空/);});
test('C and sample never displayed as verified signals',()=>{assert.equal(run({...a,strategyProfile:'C'}).length,0);assert.equal(run({...a,type:'strategy-observation',strategyProfile:'C'}).length,0);assert.equal(run({...a,sample:true}).length,0);});
test('phone proof is explicitly only connection test',()=>{const p=run({schema:a.schema,type:'connection-test',test:true,issuedAt:a.issuedAt})[0];assert.match(p.t,/B版介面連線測試/);assert.match(p.o.body,/並非交易訊號或B級策略啟用證明/);});

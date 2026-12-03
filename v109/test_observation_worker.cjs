const {test}=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const now=Date.parse('2026-12-04T02:00:00Z');
class FixedDate extends Date {static now(){return now}}
const code=fs.readFileSync('sw.js','utf8');
function run(p){const handlers={},shown=[];vm.runInNewContext(code,{Date:FixedDate,self:{addEventListener:(k,f)=>handlers[k]=f,registration:{scope:'https://example.invalid/',showNotification:(t,o)=>{shown.push({t,o});return Promise.resolve()}}}});handlers.push({data:{json:()=>p},waitUntil:()=>{}});return shown;}
const c={schema:'daytrade-push-v1',type:'strategy-observation',verified:true,sample:false,symbol:'9999',direction:'LONG_CONDITIONS',strategyProfile:'C',signalId:'2026-12-04:9999:LONG_CONDITIONS:C',issuedAt:new Date(now-1000).toISOString()};
test('C explicit label, never ordinary strategy signal',()=>{const a=run(c);assert.equal(a.length,1);assert.match(a[0].t,/C級偏多觀察提醒/);assert.match(a[0].o.body,/尚未確認回踩或進場/);assert.equal(run({...c,type:'strategy-signal'}).length,0);assert.match(run({...c,direction:'SHORT_CONDITIONS',signalId:'2026-12-04:9999:SHORT_CONDITIONS:C'})[0].t,/偏空/);});
test('C stale future sample malformed or wrong profile blocked',()=>{for(const p of [{...c,issuedAt:new Date(now-91000).toISOString()},{...c,issuedAt:new Date(now+1).toISOString()},{...c,sample:true},{...c,strategyProfile:'B'},{...c,signalId:'bad'}])assert.equal(run(p).length,0);});
test('A/B and connection test stay distinct',()=>{let a={...c,type:'strategy-signal',signalId:c.signalId.slice(0,-2)};delete a.strategyProfile;assert.match(run(a)[0].t,/做多條件候選/);assert.match(run({...a,strategyProfile:'B'})[0].t,/B級/);assert.match(run({schema:c.schema,type:'connection-test',test:true,issuedAt:c.issuedAt})[0].t,/推播測試/);});

test('real A/B never display after original 90s or from future',()=>{let a={...c,type:'strategy-signal',signalId:c.signalId.slice(0,-2)};delete a.strategyProfile;for(const p of [a,{...a,strategyProfile:'B'}]){assert.equal(run({...p,issuedAt:new Date(now-91000).toISOString()}).length,0);assert.equal(run({...p,issuedAt:new Date(now+1).toISOString()}).length,0);}});

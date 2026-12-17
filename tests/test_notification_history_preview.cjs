const {test}=require('node:test'),assert=require('node:assert/strict');
const {previewHistory,previewHistoryScoped,LIVE_MS,MAX_HISTORY_MS}=require('../research/notification_history_preview.cjs');
const now=Date.parse('2026-12-15T04:00:00Z');
const row={synthetic:true,symbol:'DEMO-01',direction:'SHORT_CONDITIONS',issued:now-LIVE_MS,profile:'B',displayRequested:true};
test('preview disabled by default; rejects real identifiers and unmarked rows',()=>{
 assert.deepEqual(previewHistory([row],now),[]);
 assert.deepEqual(previewHistory([{...row,symbol:'3481'},{...row,synthetic:false}],now,true),[]);
});
test('only expired rows within proposed rolling seven days',()=>{
 const rows=[{...row,issued:now-LIVE_MS+1},{...row,issued:now+1},row,{...row,issued:now-MAX_HISTORY_MS},{...row,issued:now-MAX_HISTORY_MS+1}];
 const out=previewHistory(rows,now,true);
 assert.equal(out.length,2);assert.equal(out[0].issued,row.issued);
 assert.ok(out.every(r=>r.state==='已過期'&&r.actionable===false));
});
test('field allowlist, newest first and no duplicates or unconfirmed requests',()=>{
 const out=previewHistory([{...row,raw:'secret',price:100},row,{...row,direction:'LONG_CONDITIONS',issued:row.issued-1},{...row,displayRequested:false}],now,true);
 assert.equal(out.length,2);assert.equal(out[0].direction,'SHORT_CONDITIONS');
 assert.doesNotMatch(JSON.stringify(out),/secret|price|raw/);
 assert.equal(out[0].displayState,'本機顯示請求成功');
});

test('scoped synthetic permission is market-specific, default off and rejects unknown markets',()=>{
 const fixtures=[{...row,market:'TWSE'},{...row,market:'TPEx'},{...row,market:'UNKNOWN'}];
 assert.deepEqual(previewHistoryScoped(fixtures,now,{}),[]);
 const policy={synthetic:true,ownerLocal:true,markets:{TWSE:{syntheticApproval:true,maxAgeMs:86400000,fields:['symbol','direction']}}};
 const out=previewHistoryScoped(fixtures,now,policy);
 assert.deepEqual(out,[{synthetic:true,state:'已過期',actionable:false,symbol:row.symbol,direction:row.direction}]);
 assert.deepEqual(previewHistoryScoped(fixtures,now,{...policy,ownerLocal:false}),[]);
});
test('scoped synthetic retention uses the narrower term and field whitelist',()=>{
 const policy={synthetic:true,ownerLocal:true,markets:{TPEx:{syntheticApproval:true,maxAgeMs:86400000,fields:['issued']}}};
 assert.equal(previewHistoryScoped([{...row,market:'TPEx',issued:now-86400000}],now,policy).length,0);
 assert.deepEqual(previewHistoryScoped([{...row,market:'TPEx'}],now,policy),[{synthetic:true,state:'已過期',actionable:false,issued:row.issued}]);
 assert.equal(previewHistoryScoped([{...row,market:'TPEx',symbol:'3481'}],now,policy).length,0);
 const bad={...policy,markets:{TPEx:{...policy.markets.TPEx,fields:['price']}}};
 assert.deepEqual(previewHistoryScoped([{...row,market:'TPEx'}],now,bad),[]);
});

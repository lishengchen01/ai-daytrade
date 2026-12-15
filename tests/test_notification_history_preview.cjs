const {test}=require('node:test'),assert=require('node:assert/strict');
const {previewHistory,LIVE_MS,MAX_HISTORY_MS}=require('../research/notification_history_preview.cjs');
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

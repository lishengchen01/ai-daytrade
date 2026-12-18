const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs'),vm=require('node:vm');
const html=fs.readFileSync('index.html','utf8');
const code=html.match(/<script id="health-readonly-script">([\s\S]*?)<\/script>/)[1];
const ids=[...html.matchAll(/\bid="([^"]+)"/g)].map(x=>x[1]);
const now=Date.parse("2026-11-30T14:40:00Z");
class FixedDate extends Date {static now(){return now}}
const market=["上市","上櫃"];
function payload(day="2026-11-30"){
 return {fetched:"2026-11-30T13:29:25Z",
 rows:market.map((m,i)=>({market:m,date:day,symbol:i?"6488":"2330"})),
 sources:market.map(m=>({market:m,ok:true,count:1,url:m==="上市"?"https://www.twse.com.tw/exchangeReport/STOCK_DAY_ALL?response=open_data":"https://www.tpex.org.tw/openapi/v1/tpex_mainboard_daily_close_quotes"}))};
}
function harness({data=payload(),privateResponse={status:"online",mode:"private-research",place_order:false},base="https://private.example/",publicFail=false,privateFail=false,permission="granted",subscription=true,header="2026-11-30"}={}){
 const fields=Object.fromEntries(ids.map(id=>[id,{textContent:"",value:"",open:false,disabled:false,handlers:{},addEventListener(k,f){this.handlers[k]=f}}]));
 fields["release-info"].textContent="首頁更新：2026-11-30 22:13｜行情交易日："+header;
 fields.push1071url.value=base;fields.push1071pair.value="secret-not-for-health";
 const calls=[];
 const context={document:{getElementById:id=>fields[id]},Date:FixedDate,Intl,URL,AbortController,setTimeout,clearTimeout,location:{hostname:"lishengchen01.github.io"},Notification:{permission},navigator:{serviceWorker:{getRegistration:async()=>({pushManager:{getSubscription:async()=>subscription?{}:null}})}},fetch:async(url,opts)=>{
  calls.push({url,opts});const pub=url.startsWith("./quotes.json?");
  if(pub?publicFail:privateFail)throw Error("network");
  return {ok:true,json:async()=>pub?data:privateResponse};
 }};
 vm.runInNewContext(code,context);
 return {fields,calls,click:()=>fields["health-refresh"].handlers.click(),value:id=>fields[id].textContent};
}
test("actual data date/count and explicit read-only scope",async()=>{const h=harness();await h.click();assert.equal(h.value("health-day"),"2026-11-30");assert.equal(h.value("health-count"),"1／1");assert.equal(h.value("health-source"),"官方 CSV 備援");assert.equal(h.value("health-match"),"日期一致");assert.match(h.value("health-private"),/非掃描驗證/);assert.match(h.value("health-sub"),/未驗證送達/);assert.equal(h.value("health-notify"),"已允許");assert.match(h.value("health-checked"),/2026-11-30 22:40/);});
test("requests send no token or cookies and reject redirects",async()=>{const h=harness();await h.click();assert.equal(h.calls.length,2);for(const c of h.calls){assert.equal(c.opts.method,"GET");assert.equal(c.opts.cache,"no-store");assert.equal(c.opts.credentials,"omit");assert.equal(c.opts.redirect,"error");assert.equal(c.opts.referrerPolicy,"no-referrer");assert.deepEqual(Object.keys(c.opts.headers),["Accept"]);assert.doesNotMatch(JSON.stringify(c),/secret-not-for-health/);}assert.match(h.calls[0].url,/health=/);assert.equal(h.calls[1].url,"https://private.example/api/v1/health");});
test("mixed market dates rejected",async()=>{const d=payload();d.rows[0].date="2026-11-27";const h=harness({data:d});await h.click();assert.match(h.value("health-quotes"),/未通過/);assert.equal(h.value("health-day"),"—");});
test("missing, duplicate and mismatched sources rejected",async()=>{for(const d of [{}, {...payload(),sources:[payload().sources[0],payload().sources[0]]},{...payload(),rows:[...payload().rows,payload().rows[0]]}]){const h=harness({data:d});await h.click();assert.match(h.value("health-quotes"),/未通過/);}});
test("old data stays old, not declared latest",async()=>{const h=harness({data:payload("2026-11-27")});await h.click();assert.match(h.value("health-quotes"),/非今日/);assert.equal(h.value("health-day"),"2026-11-27");assert.match(h.value("health-match"),/不同/);});
test("too-old and future dates",async()=>{const old=harness({data:payload("2026-11-20")});await old.click();assert.match(old.value("health-quotes"),/過期/);const future=harness({data:payload("2026-12-01")});await future.click();assert.match(future.value("health-quotes"),/未通過/);});
test("bad timestamp rejected",async()=>{for(const fetched of ["2026-11-30T13:29:25","2026-12-01T13:29:25Z","bad"]){const h=harness({data:{...payload(),fetched}});await h.click();assert.match(h.value("health-quotes"),/未通過/);}});
test("failure clears previous display",async()=>{const d=payload(),h=harness({data:d});await h.click();assert.equal(h.value("health-day"),"2026-11-30");d.rows=[];await h.click();assert.equal(h.value("health-day"),"—");});
test("public failure independent of private connectivity",async()=>{const h=harness({publicFail:true});await h.click();assert.match(h.value("health-quotes"),/未通過/);assert.match(h.value("health-private"),/服務可連線/);});
test("private failure independent of public data",async()=>{const h=harness({privateFail:true,permission:"denied",subscription:false});await h.click();assert.equal(h.value("health-day"),"2026-11-30");assert.equal(h.value("health-private"),"無法確認連線");assert.equal(h.value("health-notify"),"已拒絕");assert.equal(h.value("health-sub"),"未訂閱");});
test("bad or missing configured endpoint does not call remote",async()=>{for(const base of ["","http://private.example","https://u:p@private.example","https://private.example/path","https://lishengchen01.github.io"]){const h=harness({base});await h.click();assert.equal(h.calls.length,1);}});
test("unknown health response never declares online",async()=>{const h=harness({privateResponse:{status:"online",place_order:true}});await h.click();assert.equal(h.value("health-private"),"回應格式未確認");});
test("automatic notification homepage contains no manual selector or synthetic plan",()=>{assert.doesNotMatch(html,/id="(?:trade-scan|trade-direction|intraday-selection)"/);assert.doesNotMatch(html,/立即智慧選股|盤中掃描尚未接通 APP/);assert.match(html,/id="automatic-notifications"/);assert.match(html,/自動通知，不需手動選股/);assert.match(html,/掃描模式<\/small><strong>Windows 背景/);assert.doesNotMatch(html,/每5分鐘/);assert.match(html,/V1\.09\.1 推播上限<\/small><strong>每股 100 元（含）/);assert.match(html,/90秒/);assert.match(html,/公開首頁不顯示私人掃描器即時狀態/);assert.match(html,/尚未接入私人營運狀態/);assert.doesNotMatch(html,/id="plan-preview-content"/);assert.match(html,/id="push1073persistStatus"/);assert.match(html,/id="notify1061test"/);assert.match(html,/id="notification-settings"/);assert.equal(new Set(ids).size,ids.length);});

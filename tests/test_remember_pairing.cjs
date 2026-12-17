// Offline tests for opt-in remember-pairing behavior. No API or device secrets.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const script = fs.readFileSync(path.join(__dirname, "..", "push-v1071.js"), "utf8");
const STORAGE_KEY = "private-push-pairing-v1073";
const base = "https://owner-private.example";
const token = "test-only-48-character-pairing-value-0000000000000000";

function load(storage, sent = 1, backup = null) {
  const els = {};
  const node = id => {
    if (!els[id]) {
      const listeners = {};
      els[id] = {value:"", checked:false, disabled:false, textContent:"",
        listeners, addEventListener:(event,fn)=>{listeners[event]=fn;}};
    }
    return els[id];
  };
  const localStorage = {
    getItem: key => storage.has(key) ? storage.get(key) : null,
    setItem: (key,value) => storage.set(key,String(value)),
    removeItem: key => storage.delete(key)
  };
  const requests = [];
  const notification = {permission:"granted", requestPermission:async()=>"granted"};
  const ctx = {
    document: {getElementById:node},
    window: {matchMedia:()=>({matches:true}),Notification:notification,PushManager:function(){}},
    Notification: notification,
    navigator: {standalone:true,userAgent:"iPhone", serviceWorker:{
      getRegistration:async()=>({pushManager:{getSubscription:async()=>({endpoint:"https://web.push.apple.com/a"})}}),
      register:async()=>({}), ready:Promise.resolve({pushManager:{
        getSubscription:async()=>({toJSON:()=>({endpoint:"https://web.push.apple.com/a",keys:{p256dh:"x".repeat(50),auth:"y".repeat(22)}})})
      }})
    }},
    PushManager:function(){},
    localStorage,
    location:{protocol:"https:",hostname:"lishengchen01.github.io"},
    URL, Uint8Array, AbortController,
    atob: b64 => Buffer.from(b64, "base64").toString("binary"),
    setTimeout:()=>1, clearTimeout:()=>{},
    fetch:async (url, opts)=>{
      requests.push({url,opts});
      return {ok:true,status:200,json:async()=>url.endsWith("/active-notification")?backup:({sent,publicKey:"e".repeat(87),registered:true})};
    }
  };
  vm.runInNewContext(script, ctx, {filename:"push-v1071.js"});
  return {els, requests, readBackup:ctx.window.daytradeReadPrivateHandoff,ctx};
}

async function run() {
  const storage = new Map([["private-push-service-v1071", base]]);
  let a = load(storage);
  assert.equal(a.els.push1071pair.value, "", "default is never remembered");
  a.els.push1071url.value = base;
  a.els.push1071pair.value = token;
  a.els.push1073remember.checked = true;
  await a.els.push1071test.onclick();
  assert.equal(JSON.parse(storage.get(STORAGE_KEY)).token, token);
  assert.equal(a.requests[0].opts.headers.Authorization, "Bearer " + token);

  a = load(storage);
  assert.equal(a.els.push1071pair.value, token, "reopen restores saved token");
  assert.equal(a.els.push1073remember.checked, true);
  a.els.push1073remember.checked = false;
  a.els.push1073remember.listeners.change();
  assert.equal(storage.has(STORAGE_KEY), false, "opt-out immediately forgets token");
  assert.equal(a.els.push1071pair.value, token, "current session may still use token");

  a.els.push1073remember.checked = true;
  await a.els.push1071test.onclick();
  a.els.push1073forget.onclick();
  assert.equal(storage.has(STORAGE_KEY), false, "forget button deletes stored token");
  assert.equal(a.els.push1071pair.value, "", "forget removes visible field only");
  assert.match(a.els.push1071status.textContent, /訂閱不受影響/);

  const failed = new Map([["private-push-service-v1071", base]]);
  const bad = load(failed, 0);
  bad.els.push1071pair.value = token;
  bad.els.push1073remember.checked = true;
  await bad.els.push1071test.onclick();
  assert.equal(failed.has(STORAGE_KEY), false, "server that sent zero pushes never stores token");

  // Regression: iPhone had existing push subscription, but V1.07.3
  // had no legacy saved URL when user only tapped Remote Test.
  const noLegacyUrl = new Map();
  const first = load(noLegacyUrl);
  first.els.push1071url.value = base;
  first.els.push1071pair.value = token;
  first.els.push1073remember.checked = true;
  await first.els.push1071test.onclick();
  assert.equal(noLegacyUrl.get("private-push-service-v1071"), base,
    "remote test must persist the URL required for reopening");
  assert.match(first.els.push1073persistStatus.textContent, /成功讀回/,
    "visible diagnostics must confirm the stored value was read back");
  const reopened = load(noLegacyUrl);
  assert.equal(reopened.els.push1071url.value, base);
  assert.equal(reopened.els.push1071pair.value, token);
  assert.equal(reopened.els.push1073remember.checked, true);
  assert.match(reopened.els.push1073persistStatus.textContent, /已從此裝置恢復/);

  // Recovery if legacy URL key was cleared but the bound token remained.
  noLegacyUrl.delete("private-push-service-v1071");
  const recovered = load(noLegacyUrl);
  assert.equal(recovered.els.push1071url.value, base);
  assert.equal(recovered.els.push1071pair.value, token);
  assert.equal(recovered.els.push1073remember.checked, true);

  const noOptIn = new Map([["private-push-service-v1071", base]]);
  const b = load(noOptIn);
  b.els.push1071pair.value = token;
  await b.els.push1071test.onclick();
  assert.equal(noOptIn.has(STORAGE_KEY), false, "not checked means no storage");

  const otherUrl = new Map([
    ["private-push-service-v1071", base],
    [STORAGE_KEY, JSON.stringify({base,token})]
  ]);
  const c = load(otherUrl);
  c.els.push1071url.value = "https://changed-private.example";
  c.els.push1071url.listeners.change();
  assert.equal(c.els.push1071pair.value, "", "saved pairing token not reused with another server");
  assert.equal(otherUrl.has(STORAGE_KEY), false);
  const go = new Map([[STORAGE_KEY, JSON.stringify({base,token})],["private-push-service-v1071",base]]);
  const row={symbol:"9999",direction:"SHORT_CONDITIONS",profile:"B",issued:Date.now()-1000,providerAccepted:true};
  const handoff=load(go,1,{schema:"daytrade-live-handoff-v1",row});
  const code="a".repeat(32);
  const recoveredRow=await handoff.readBackup(code);
  assert.equal(recoveredRow.via,"private-backup");
  assert.equal(handoff.requests[0].url,base+"/api/v1/active-notification");
  assert.equal(handoff.requests[0].opts.redirect,"error");
  assert.equal(handoff.requests[0].opts.cache,"no-store");
  assert.equal(handoff.requests[0].opts.credentials,"omit");
  assert.deepEqual(JSON.parse(handoff.requests[0].opts.body),{lookup:code,endpoint:"https://web.push.apple.com/a"});
  assert.equal(go.size,2);
  assert.equal(await handoff.readBackup("bad"),null);
  handoff.ctx.document.hidden=true;
  assert.equal(await handoff.readBackup(code),null);
  const old=load(go,1,{schema:"daytrade-live-handoff-v1",row:{...row,issued:Date.now()-90000}});
  assert.equal(await old.readBackup(code),null);
  const unpaired=load(new Map(),1,{schema:"daytrade-live-handoff-v1",row});
  assert.equal(await unpaired.readBackup(code),null);
  assert.equal(unpaired.requests.length,0);
  console.log("PASS: save on test, readback diagnostics, reopen, missing legacy URL recovery, opt-out, forget, auth failure, URL mismatch");
}

run().catch(e=>{console.error(e);process.exitCode=1;});

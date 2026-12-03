import {test} from "node:test";
import assert from "node:assert/strict";
import {decode,encode,options,serialize,mount} from "./browser_lab.mjs";
const bytes=(n=32)=>new Uint8Array(n).fill(7);
const challenge=encode(bytes());
const registration={challenge,timeout:60000,rp:{id:"127.0.0.1",name:"Lab"},user:{id:challenge,name:"owner",displayName:"Owner"},pubKeyCredParams:[{type:"public-key",alg:-7}],authenticatorSelection:{userVerification:"required"}};
const assertion={challenge,timeout:60000,rpId:"127.0.0.1",userVerification:"required",allowCredentials:[{type:"public-key",id:challenge}]};
const credential={type:"public-key",id:challenge,rawId:bytes(),response:{clientDataJSON:bytes(9),attestationObject:bytes(8),authenticatorData:bytes(37),signature:bytes(64),userHandle:null}};
const result={mode:"synthetic-only",status:"not_connected",candidates:[],approved_lots:0,order_allowed:false};
const response=x=>({ok:true,json:async()=>x});
const deferred=()=>{let resolve;const promise=new Promise(r=>resolve=r);return {promise,resolve};};
function env({get=async()=>credential,create=async()=>credential,fetcher,secure=true}={}){
 const events=()=>({events:{},addEventListener(k,f){this.events[k]=f;},fire(k){return this.events[k]?.();}});
 const els=Object.fromEntries(["register","read","direction","status","selection"].map(k=>[k,{...events(),value:"all",disabled:true,textContent:""}]));
 const doc={...events(),visibilityState:"visible",getElementById:k=>els[k]};
 const timers=new Map();let id=0,t=0;const win={...events(),isSecureContext:secure,location:{protocol:"https:",hostname:"127.0.0.1"},AbortController,
 setTimeout(fn){timers.set(++id,fn);return id;},clearTimeout(i){timers.delete(i);}};
 const calls=[];const f=async(path,init)=>{
  calls.push({path,init,body:JSON.parse(init.body)});
  if(fetcher)return fetcher(path,init);
  return response(path.endsWith("/options")?(path.startsWith("/register")?registration:assertion):
    path.startsWith("/register")?{mode:"synthetic-only",status:"fixture_registered"}:result);
 };
 const m=mount({doc,win,creds:{get,create},fetcher:f,clock:()=>t});
 return {els,doc,win,calls,m,advance:n=>{t+=n;},timers};
}
test("canonical base64url and exact typed array slice",()=>{
 const b=new Uint8Array([1,2,3,4]);assert.deepEqual(decode(encode(b.subarray(1,3))),new Uint8Array([2,3]));
 for(const s of ["","a=","a+","AB","A"])assert.throws(()=>decode(s));
});
test("options verify RP, UV, challenge and descriptors",()=>{
 assert.equal(options(registration,"register","127.0.0.1").challenge.length,32);
 assert.deepEqual(options(assertion,"read","127.0.0.1").allowCredentials[0].id,bytes());
 assert.throws(()=>options(assertion,"read","evil.invalid"));
 assert.throws(()=>options({...assertion,userVerification:"preferred"},"read","127.0.0.1"));
 assert.throws(()=>options({...assertion,challenge:"AQ"},"read","127.0.0.1"));
});
test("serialize registration and assertion without raw credential storage",()=>{
 assert.equal(serialize(credential,"register").response.attestationObject,encode(bytes(8)));
 assert.equal(serialize(credential,"read").response.signature,encode(bytes(64)));
 assert.throws(()=>serialize({...credential,id:"AQ"},"read"));
});
test("registration and read only send same-origin POST, render no real data",async()=>{
 const x=env();await x.m.run("register");assert.match(x.els.status.textContent,/合成憑證已註冊/);
 x.els.direction.value="short";await x.m.run("read");assert.match(x.els.status.textContent,/0 張/);
 assert.deepEqual(x.calls.map(c=>c.path),["/register/options","/register/finish","/read/options","/read/finish"]);
 for(const c of x.calls){assert.equal(c.init.cache,"no-store");assert.equal(c.init.redirect,"error");assert.equal(c.init.method,"POST");assert.equal(c.init.credentials,"same-origin");}
 assert.equal(x.calls[3].body.direction,"short");
});
test("unexpected data rejected",async()=>{
 const x=env({fetcher:async p=>response(p.endsWith("/options")?assertion:{...result,candidates:[{symbol:"9999"}]})});
 await x.m.run("read");assert.match(x.els.status.textContent,/失敗/);
});
test("direction change invalidates pending credential",async()=>{
 const d=deferred(),x=env({get:()=>d.promise});const work=x.m.run("read");await new Promise(r=>setImmediate(r));
 x.els.direction.value="long";x.els.direction.fire("change");d.resolve(credential);await work;
 assert.equal(x.calls.length,1);assert.match(x.els.status.textContent,/方向已變更/);
});
test("page hidden while response pending prevents late success",async()=>{
 const d=deferred(),x=env({fetcher:async p=>p.endsWith("/options")?response(assertion):d.promise});
 const work=x.m.run("read");await new Promise(r=>setImmediate(r));
 x.doc.visibilityState="hidden";x.doc.fire("visibilitychange");d.resolve(response(result));await work;
 assert.match(x.els.status.textContent,/頁面狀態/);assert.equal(x.els.read.disabled,true);
});
test("offline and page show clear previous status",async()=>{
 const x=env();await x.m.run("read");x.win.fire("offline");assert.match(x.els.status.textContent,/連線中斷/);
 x.win.fire("pageshow");assert.equal(x.els.status.textContent,"尚未驗證");
});
test("insecure context does not fetch",async()=>{
 const x=env({secure:false});await x.m.run("read");assert.equal(x.calls.length,0);assert.equal(x.els.read.disabled,true);
});
test("abort timeout clears and suppresses late success",async()=>{
 const d=deferred(),x=env({get:()=>d.promise});const work=x.m.run("read");await new Promise(r=>setImmediate(r));
 x.advance(60000);for(const fn of x.timers.values())fn();d.resolve(credential);await work;
 assert.equal(x.calls.length,1);assert.match(x.els.status.textContent,/逾時/);
});

test("fixed fixture results clear on direction change and timeout",async()=>{
 const x=env({fetcher:async p=>response(p.endsWith("/options")?assertion:{...result,status:"qualified_read_only",candidates:["fixture_long"],remaining_ms:80000})});
 await x.m.run("read");assert.match(x.els.selection.textContent,/合成多方/);
 x.els.direction.fire("change");assert.equal(x.els.selection.textContent,"");
 await x.m.run("read");for(const fn of x.timers.values())fn();
 assert.equal(x.els.selection.textContent,"");
});
test("selection refuses real symbol and wrong direction",async()=>{
 for(const candidates of [["2330"],["fixture_short"]]){
  const x=env({fetcher:async p=>response(p.endsWith("/options")?assertion:{...result,status:"qualified_read_only",candidates,remaining_ms:80000})});
  x.els.direction.value="long";await x.m.run("read");
  assert.equal(x.els.selection.textContent,"");assert.match(x.els.status.textContent,/失敗/);
 }
});
test("no candidates is distinct from data unavailable",async()=>{
 for(const status of ["no_candidates","scan_unavailable"]){
  const x=env({fetcher:async p=>response(p.endsWith("/options")?assertion:{...result,status,remaining_ms:0})});
  await x.m.run("read");assert.match(x.els.status.textContent,status==="no_candidates"?/無候選/:/未完成/);
 }
});

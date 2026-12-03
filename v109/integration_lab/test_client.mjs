import {test,before,after} from "node:test";
import assert from "node:assert/strict";
import {spawn} from "node:child_process";
import {createInterface} from "node:readline";
import {once} from "node:events";
import {validate,mount} from "./client.mjs";
let proc, cfg;
before(async()=>{
 proc=spawn(process.env.PYTHON||"python",["-m","v109.integration_lab.server"],{stdio:["ignore","pipe","inherit"]});
 const rl=createInterface({input:proc.stdout});
 try{cfg=JSON.parse(await Promise.race([once(rl,"line").then(a=>a[0]),once(proc,"exit").then(()=>{throw Error("lab exited")}),new Promise((_,reject)=>{const t=setTimeout(()=>reject(Error("lab startup timeout")),5000);t.unref();})]));}finally{rl.close();}
});
after(async()=>{if(proc&&proc.exitCode===null){proc.kill();await once(proc,"exit");}});
const query=(d="all",s="qualified")=>fetch(cfg.url+"/api/lab/candidates?direction="+d+"&scenario="+s,{headers:{"X-Lab-Token":cfg.lab_token}});
test("HTTP -> JS parser",async()=>{const r=await query();const v=validate(await r.json(),"all");assert.equal(v.items.length,1);assert.equal(v.items[0].remaining,80000);});
test("reject injected approved lots",async()=>{const x=await (await query()).json();x.approved_lots=1;assert.throws(()=>validate(x,"all"));});
test("reject renewed expiry",async()=>{const x=await (await query()).json();x.candidates[0].expiresAt="2026-11-30T10:10:00+08:00";assert.throws(()=>validate(x,"all"));});
test("reject direction mismatch",async()=>{const x=await (await query()).json();assert.throws(()=>validate(x,"short"));});
test("blocked states have no candidate",async()=>{for(const s of ["empty","expired","data_blocked","scan_unavailable","outside","authorization_blocked"]){assert.equal(validate(await (await query("all",s)).json(),"all").items.length,0);}});
function fakeDoc(){
 const nodes={};
 for(const id of ["lab-token","trade-direction","scenario","status","candidates","plan-status","plan-fields","order-status","guide-fields","trade-scan"]){
  nodes[id]={value:"",textContent:"",children:[],listeners:{},replaceChildren(){this.children=[];},append(x){this.children.push(x);},addEventListener(k,f){this.listeners[k]=f;}};
 }
 nodes["lab-token"].value=cfg.lab_token;nodes["trade-direction"].value="all";nodes.scenario.value="qualified";
 return {nodes,getElementById:id=>nodes[id],createElement:()=>({textContent:""})};
}
test("UI click -> HTTP -> candidate -> expiry clears",async()=>{
 const doc=fakeDoc();let callback;
 const {read}=mount(doc,(path,opt)=>fetch(cfg.url+path,opt),()=>100,(fn)=>{callback=fn;return 1;},()=>{});
 await read();
 assert.equal(doc.nodes.candidates.children.length,1);
 assert.match(doc.nodes.candidates.children[0].textContent,/合成.*0 張/);
 assert.match(doc.nodes["order-status"].textContent,/禁止/);
 callback();assert.equal(doc.nodes.candidates.children.length,0);assert.equal(doc.nodes.status.textContent,"訊號過期");
});
test("failed auth clears previous UI",async()=>{
 const doc=fakeDoc();const {read}=mount(doc,(path,opt)=>fetch(cfg.url+path,opt),()=>100,()=>1,()=>{});
 await read();doc.nodes["lab-token"].value="wrong";await read();
 assert.equal(doc.nodes.candidates.children.length,0);assert.match(doc.nodes.status.textContent,/失敗/);
});
test("late result after direction change cannot render",async()=>{
 const doc=fakeDoc();let unblock;
 const gate=new Promise(r=>unblock=r);
 const {read}=mount(doc,async(path,opt)=>{const res=await fetch(cfg.url+path,opt);await gate;return res;},()=>100,()=>1,()=>{});
 const pending=read();doc.nodes["trade-direction"].value="short";doc.nodes["trade-direction"].listeners.change();unblock();await pending;
 assert.equal(doc.nodes.candidates.children.length,0);
});

test("plan binding and expiry tampering rejected",async()=>{
 for(const k of ["signal_id","expires_at"]){const x=await (await query()).json();x.plan_preview[k]="wrong";assert.throws(()=>validate(x,"all"));}
});
test("reject plan approval or wrong prices",async()=>{
 for(const [k,v] of [["approved_lots",1],["order_allowed",true],["stop_cents",6000],["net_tp2_cents",1]]){const x=await (await query()).json();x.plan_preview[k]=v;assert.throws(()=>validate(x,"all"));}
});
test("long plan renders and clears on expiry",async()=>{
 const doc=fakeDoc();let cb;
 const {read}=mount(doc,(path,opt)=>fetch(cfg.url+path,opt),()=>100,fn=>{cb=fn;return 1;},()=>{});
 await read();assert.equal(doc.nodes["plan-fields"].children.length,18);
 assert.match(doc.nodes["plan-status"].textContent,/0 張核准/);
 cb();assert.equal(doc.nodes["plan-fields"].children.length,0);
});
test("short and missing-account plan",async()=>{
 const doc=fakeDoc();const {read}=mount(doc,(path,opt)=>fetch(cfg.url+path,opt),()=>100,()=>1,()=>{});
 doc.nodes.scenario.value="qualified_short";doc.nodes["trade-direction"].value="short";await read();
 assert.equal(doc.nodes["plan-fields"].children.length,18);
 doc.nodes.scenario.value="account_blocked";doc.nodes["trade-direction"].value="all";await read();
 assert.equal(doc.nodes["plan-fields"].children.length,0);assert.match(doc.nodes["plan-status"].textContent,/資料不足/);
});
test("failed authorization clears rendered plan",async()=>{
 const doc=fakeDoc();const {read}=mount(doc,(path,opt)=>fetch(cfg.url+path,opt),()=>100,()=>1,()=>{});
 await read();assert.equal(doc.nodes["plan-fields"].children.length,18);
 doc.nodes["lab-token"].value="bad";await read();assert.equal(doc.nodes["plan-fields"].children.length,0);
});

test("guide rejects mismatched protection direction and quantity",async()=>{
 for(const [k,v] of [["exit_side","buy"],["fixture_lots",2],["approved_lots",1],["stop_relation","ge"],["stop_reference_cents",1]]){const x=await (await query("all","filled_long")).json();x.manual_guide[k]=v;assert.throws(()=>validate(x,"all"));}
});
test("manual guide renders then clears with position warning on expiry",async()=>{
 const doc=fakeDoc();let cb;doc.nodes.scenario.value="filled_long";
 const {read}=mount(doc,(path,opt)=>fetch(cfg.url+path,opt),()=>100,fn=>{cb=fn;return 1;},()=>{});
 await read();assert.equal(doc.nodes["guide-fields"].children.length,12);assert.match(doc.nodes["order-status"].textContent,/合成二擇一/);
 cb();assert.equal(doc.nodes["guide-fields"].children.length,0);assert.match(doc.nodes["order-status"].textContent,/不自動撤單/);
});
test("expired position independently warns without prices",async()=>{
 const doc=fakeDoc();doc.nodes.scenario.value="position_expired";
 const {read}=mount(doc,(path,opt)=>fetch(cfg.url+path,opt),()=>100,()=>1,()=>{});
 await read();assert.equal(doc.nodes["guide-fields"].children.length,0);assert.match(doc.nodes["order-status"].textContent,/仍有持倉/);
});
test("blocked and partial positions never render guide fields",async()=>{
 const doc=fakeDoc();const {read}=mount(doc,(path,opt)=>fetch(cfg.url+path,opt),()=>100,()=>1,()=>{});
 for(const s of ["partial_fill","pending_entry","existing_protection","position_unverified","authorization_blocked"]){doc.nodes.scenario.value=s;await read();assert.equal(doc.nodes["guide-fields"].children.length,0);}
});

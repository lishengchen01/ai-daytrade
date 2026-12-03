// Synthetic-only browser ceremony. Browser and server must independently verify.
const DIR=new Set(["all","long","short"]);
export function decode(s){
 if(typeof s!=="string"||!s.length||s.length>32768||!/^[A-Za-z0-9_-]+$/.test(s))throw Error("encoding");
 const raw=atob(s.replace(/-/g,"+").replace(/_/g,"/")+"=".repeat((4-s.length%4)%4));
 const b=Uint8Array.from(raw,c=>c.charCodeAt(0));
 if(encode(b)!==s)throw Error("noncanonical");
 return b;
}
export function encode(value){
 let b;
 if(value instanceof ArrayBuffer)b=new Uint8Array(value);
 else if(ArrayBuffer.isView(value))b=new Uint8Array(value.buffer,value.byteOffset,value.byteLength);
 else throw Error("invalid buffer");
 if(!b.length||b.length>32768)throw Error("invalid length");
 return btoa(Array.from(b,c=>String.fromCharCode(c)).join("")).replace(/\+/g,"-").replace(/\//g,"_").replace(/=+$/,"");
}
function descriptors(x){
 if(x===undefined)return undefined;
 if(!Array.isArray(x)||x.length>16)throw Error("invalid list");
 return x.map(c=>{
  if(!c||c.type!=="public-key")throw Error("invalid descriptor");
  return {type:"public-key",id:decode(c.id)};
 });
}
export function options(raw,kind,host){
 if(!raw||typeof raw!=="object"||!["register","read"].includes(kind)||host!=="127.0.0.1")throw Error("fixture only");
 const challenge=decode(raw.challenge);
 if(challenge.length!==32||raw.timeout!==60000)throw Error("invalid challenge");
 if(kind==="register"){
  if(raw.rp?.id!==host||typeof raw.rp?.name!=="string"||raw.authenticatorSelection?.userVerification!=="required"||
     !Array.isArray(raw.pubKeyCredParams)||!raw.pubKeyCredParams.length||!raw.user||typeof raw.user.name!=="string"||typeof raw.user.displayName!=="string")throw Error("invalid registration");
  return {challenge,rp:{id:host,name:raw.rp.name},user:{id:decode(raw.user.id),name:raw.user.name,displayName:raw.user.displayName},
   pubKeyCredParams:raw.pubKeyCredParams.map(p=>{
    if(p.type!=="public-key"||!Number.isInteger(p.alg))throw Error("algorithm");
    return {type:p.type,alg:p.alg};
   }),timeout:60000,attestation:"none",authenticatorSelection:{userVerification:"required"},
   excludeCredentials:descriptors(raw.excludeCredentials)||[]};
 }
 if(raw.rpId!==host||raw.userVerification!=="required"||!raw.allowCredentials?.length)throw Error("invalid assertion");
 return {challenge,rpId:host,userVerification:"required",timeout:60000,allowCredentials:descriptors(raw.allowCredentials)};
}
export function serialize(c,kind){
 if(!c||c.type!=="public-key"||!c.response||encode(c.rawId)!==c.id)throw Error("credential");
 const response={clientDataJSON:encode(c.response.clientDataJSON)};
 if(kind==="register")response.attestationObject=encode(c.response.attestationObject);
 else if(kind==="read"){
  response.authenticatorData=encode(c.response.authenticatorData);response.signature=encode(c.response.signature);
  if(c.response.userHandle!==null&&c.response.userHandle!==undefined)response.userHandle=encode(c.response.userHandle);
 }else throw Error("operation");
 return {id:c.id,rawId:encode(c.rawId),type:"public-key",response};
}
export function mount({doc,win,creds,fetcher,clock=()=>performance.now()}){
 const by=id=>doc.getElementById(id),reg=by("register"),read=by("read"),direction=by("direction"),status=by("status");
 let generation=0,controller=null,timer=null;
 const selection=by("selection");
 const enabled=win.isSecureContext===true&&win.location.protocol==="https:"&&win.location.hostname==="127.0.0.1"&&
   typeof creds?.create==="function"&&typeof creds?.get==="function"&&typeof win.AbortController==="function";
 function clear(message){
  ++generation;
  if(controller){controller.abort();controller=null;}
  if(timer!==null){win.clearTimeout(timer);timer=null;}
  status.textContent=message;
  if(selection)selection.textContent="";
  reg.disabled=read.disabled=!enabled||doc.visibilityState!=="visible";
 }
 function current(g,signal,start){
  const elapsed=clock()-start;
  return g===generation&&!signal.aborted&&doc.visibilityState==="visible"&&Number.isFinite(elapsed)&&elapsed>=0&&elapsed<60000;
 }
 async function request(path,data,signal){
  const r=await fetcher(path,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(data),cache:"no-store",redirect:"error",credentials:"same-origin",signal});
  if(!r.ok)throw Error("blocked");
  return r.json();
 }
 async function run(kind){
  clear("尚未驗證");
  if(!enabled||doc.visibilityState!=="visible")return;
  const d=direction.value;
  if(!DIR.has(d))return;
  const g=generation, start=clock();
  controller=new win.AbortController();const signal=controller.signal;
  reg.disabled=read.disabled=true;
  status.textContent="等待測試驗證";
  timer=win.setTimeout(()=>{if(g===generation)clear("驗證已逾時");},60000);
  try{
   const path=kind==="register"?"/register":"/read";
   const base=kind==="register"?{}:{direction:d};
   const raw=await request(path+"/options",base,signal);
   if(!current(g,signal,start))return;
   const publicKey=options(raw,kind,win.location.hostname);
   const credential=await (kind==="register"?creds.create({publicKey,signal}):creds.get({publicKey,signal}));
   if(!current(g,signal,start))return;
   const result=await request(path+"/finish",{...base,credential:serialize(credential,kind)},signal);
   if(!current(g,signal,start))return;
   if(kind==="register"){
    if(result?.mode!=="synthetic-only"||result.status!=="fixture_registered"||Object.keys(result).length!==2)throw Error("unexpected result");
    clear("合成憑證已註冊；尚非本人 iPhone 註冊");
   }else{
    if(result?.mode!=="synthetic-only"||result.approved_lots!==0||result.order_allowed!==false||
       !Array.isArray(result.candidates))throw Error("unexpected data");
    if(result.status==="not_connected"&&Object.keys(result).length===5&&result.candidates.length===0){
     clear("合成雙重驗證通過；正式資料未接通，0 張");
    }else{
     const states={no_candidates:"合成掃描完成：無候選",scan_stale:"合成訊號已過期",scan_unavailable:"合成掃描未完成",
       data_blocked:"合成資料健康檢查未通過",outside_or_unverified_session:"合成交易時段未確認",
       authorization_blocked:"合成授權未確認",clock_invalid:"合成時鐘異常",retention_timer_failed:"合成保留計時失敗"};
     if(Object.keys(result).length!==6||!Number.isInteger(result.remaining_ms)||result.remaining_ms<0||result.remaining_ms>90000)throw Error("unexpected data");
     if(result.status==="qualified_read_only"){
      const labels={fixture_long:"合成多方候選（非交易訊號）",fixture_short:"合成空方候選（非交易訊號）"};
      const rows=result.candidates;
      if(!selection||rows.length<1||rows.length>2||new Set(rows).size!==rows.length||
         rows.some(x=>!Object.hasOwn(labels,x)||(d==="long"&&x!=="fixture_long")||(d==="short"&&x!=="fixture_short")))throw Error("unexpected fixture");
      const ttl=result.remaining_ms-(clock()-start);
      if(!Number.isFinite(ttl)||ttl<=0){clear("合成訊號已過期");return;}
      clear("合成智慧選股驗證成功；0 張");
      selection.textContent=rows.map(x=>labels[x]).join("；");
      const currentGeneration=generation;
      timer=win.setTimeout(()=>{if(currentGeneration===generation)clear("合成訊號已過期");},ttl);
     }else{
      if(!Object.hasOwn(states,result.status)||result.candidates.length!==0||result.remaining_ms!==0)throw Error("unexpected state");
      clear(states[result.status]);
     }
    }
   }
  }catch{if(g===generation)clear("驗證失敗或取消；不提供資料");}
 }
 reg.addEventListener("click",()=>run("register"));
 read.addEventListener("click",()=>run("read"));
 direction.addEventListener("change",()=>clear("方向已變更，須重新驗證"));
 doc.addEventListener("visibilitychange",()=>clear("頁面狀態變更，須重新驗證"));
 win.addEventListener("pagehide",()=>clear("已離開，須重新驗證"));
 win.addEventListener("pageshow",()=>clear("尚未驗證"));
 win.addEventListener("offline",()=>clear("連線中斷，須重新驗證"));
 clear(enabled?"尚未驗證":"不支援安全實驗環境");
 return {run};
}
if(typeof document!=="undefined"&&typeof window!=="undefined"){
 mount({doc:document,win:window,creds:navigator.credentials,fetcher:fetch});
}

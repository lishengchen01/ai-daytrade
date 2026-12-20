"""R10: fixed-universe, real-history, local-memory exploratory replay.
No order/push/install, raw persistence, or deployment. Historical TWSE
eligibility is reconstructed, NOT a verified pre-open/account manifest.
"""
from collections import Counter
from dataclasses import asdict, replace
from datetime import date, datetime, timedelta
from pathlib import Path
import argparse, hashlib, json, os, subprocess, sys, time, urllib.request, urllib.parse, urllib.error
from v109 import r09_history_depth as h
from v109 import r05_quality_probe as q
from v109 import r08_attribution as a
from v109 import continuation_capital_r04 as r
from v109.point_in_time_regime import Eligibility, parse_fugle_day
from v109.r06_gap_audit import audit, N, TW
from v109.attack_defense_replay import Rules

SYMBOLS=("1101","1216","2303","2884") # earlier R05/R06 QA names, frozen before R10 returns
GROUPS=tuple(tuple(h.DAYS[i:i+20]) for i in (0,20,40))
LABELS=("discovery","holdout","final")
# Scenario only, not owner's actual fee rate, capital or risk authorization.
RULES=Rules(.02,2.,14,.5,30,35.,35.)
CAP=r.Capital(200000.,200000.,2000.,2)
POLICY="R10/memory-only-retrospective-eligibility-v2"
SAFE={"policy":POLICY,"deploy_allowed":False,"raw_saved":False,"order_placed":False,
      "push_sent":False,"costs_confirmed":False,"preopen_eligibility_verified":False,
      "broker_account_eligibility_verified":False,"actual_fill_model":False}
TWSE="https://www.twse.com.tw/exchangeReport/TWTB4U"
MAX_BYTES=4_000_000

def plan():
    return {"calendar":h.calendar(),"symbols":list(SYMBOLS),"groups":[len(x) for x in GROUPS],
            "stock_days":len(SYMBOLS)*len(h.DAYS),"rules_scenario":asdict(RULES),
            "capital_scenario":asdict(CAP),"price_limit":100,"fixed_target_r":2,
            "descriptive_fixed_target_r":1,"max_fugle_requests":12,
            "max_public_requests":60,"final_requires_both_screen_blocks_pass":True,
            "public_transport":"WINDOWS_SYSTEM_CURL_SCHANNEL_VERIFIED_HTTPS",
            "private_transport":"UNCHANGED_STRICT_PYTHON_HTTPS",
            "sample_is_marketwide":False}

def get_json(url, headers):
    req=urllib.request.Request(url,headers=headers)
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),q.NoRedirect())
    try:
        with opener.open(req,timeout=15) as resp:
            data=resp.read(MAX_BYTES+1)
            if len(data)>MAX_BYTES:raise q.Blocked("RESPONSE_TOO_LARGE")
            return json.loads(data)
    except urllib.error.HTTPError as exc:
        raise q.Blocked("HTTP_"+str(exc.code)) from None

def public_curl(day, *, runner=subprocess.run, platform=sys.platform):
    """Public TWSE only. Use the Windows OS trust store/Schannel without
    weakening verification. Never accept an arbitrary URL/header/key.
    No config files, proxy, redirect following, or auto retry.
    """
    if day not in h.DAYS:raise q.Blocked("UNPLANNED_DATE")
    if platform!="win32":raise q.Blocked("TWSE_WINDOWS_SCHANNEL_REQUIRED")
    curl=str(Path(os.environ.get("SystemRoot",r"C:\Windows"))/"System32"/"curl.exe")
    url=TWSE+"?"+urllib.parse.urlencode({"response":"json","date":day.strftime("%Y%m%d"),"selectType":"All"})
    try:
        version=runner([curl,"-q","--version"],capture_output=True,timeout=8,check=False)
        # Verify actual TLS backend before ANY public HTTP request.
        header=version.stdout.splitlines()[:1]
        if version.returncode or not header or b"Schannel" not in header[0].split():
            raise q.Blocked("TWSE_SCHANNEL_BACKEND_UNVERIFIED")
        response=runner([curl,"-q","--fail","--silent","--show-error","--noproxy","*",
            "--max-time","20","--max-filesize",str(MAX_BYTES),"--proto","=https",
            "--write-out","\n%{http_code}",url],capture_output=True,timeout=25,check=False)
    except FileNotFoundError:raise q.Blocked("TWSE_SYSTEM_CURL_NOT_FOUND") from None
    except subprocess.TimeoutExpired:raise q.Blocked("TWSE_CURL_TIMEOUT") from None
    except OSError:raise q.Blocked("TWSE_CURL_LAUNCH_FAILED") from None
    # Do not record stderr/body or follow redirects. Fail on non-200.
    if response.returncode:raise q.Blocked("TWSE_CURL_EXIT_"+str(response.returncode))
    body,sep,code=response.stdout.rpartition(b"\n")
    if not sep or code!=b"200":raise q.Blocked("TWSE_HTTP_NOT_200")
    if len(body)>MAX_BYTES:raise q.Blocked("TWSE_RESPONSE_TOO_LARGE")
    try:return json.loads(body)
    except (ValueError,UnicodeError):raise q.Blocked("TWSE_JSON_INVALID") from None

def daily_report(day):
    return public_curl(day)

def eligibility_report(payload,day):
    """The dated retrospective official table is not proof of what was known
    at 09:00. Never read trading volume/amount or infer restrictions from it."""
    if not isinstance(payload,dict) or payload.get("stat")!="OK":
        raise q.Blocked("TWSE_REPORT_UNAVAILABLE")
    if str(payload.get("date",""))!=day.strftime("%Y%m%d"):
        raise q.Blocked("TWSE_DATE_UNVERIFIED")
    tables=payload.get("tables",[payload])
    if not isinstance(tables,list):raise q.Blocked("TWSE_SCHEMA")
    matches=[]
    for t in tables:
        if not isinstance(t,dict):continue
        fields=t.get("fields");data=t.get("data")
        if not isinstance(fields,list) or not isinstance(data,list):continue
        fields=["".join(str(f).split()) for f in fields]
        codes=[i for i,f in enumerate(fields) if f in ("證券代號","股票代號")]
        flags=[i for i,f in enumerate(fields) if "暫停" in f and
               ("現股賣出後" in f or "先賣後買" in f)]
        if len(codes)!=1 or len(flags)!=1:continue
        matches.append((codes[0],flags[0],data))
    if len(matches)!=1:raise q.Blocked("TWSE_ELIGIBILITY_SCHEMA")
    ci,fi,data=matches[0]
    found={}
    for row in data:
        if not isinstance(row,list) or len(row)<=max(ci,fi):
            raise q.Blocked("TWSE_ROW_SCHEMA")
        code=str(row[ci]).strip()
        if code not in SYMBOLS:continue
        flag=str(row[fi]).strip() if row[fi] is not None else None
        if code in found:raise q.Blocked("TWSE_DUPLICATE_CODE")
        if flag not in ("","Y","N","是","否","*","Ｙ","Ｖ","V","暫停"):
            raise q.Blocked("TWSE_UNKNOWN_RESTRICTION")
        # No invented preopen timestamp. Only source's historical direction.
        found[code]=Eligibility(code,day,"TWSE",None,True,flag in ("","N","否"))
    if set(found)!=set(SYMBOLS):raise q.Blocked("TWSE_FIXED_UNIVERSE_MISSING")
    return found

def fetch_range(symbol,dates,key):
    if symbol not in SYMBOLS or dates not in GROUPS:raise q.Blocked("UNPLANNED_REQUEST")
    params={"from":dates[0].isoformat(),"to":dates[-1].isoformat(),
            "timeframe":"1","sort":"asc","fields":"open,high,low,close,volume,average"}
    return get_json(q.BASE+symbol+"?"+urllib.parse.urlencode(params),
                    {"X-API-KEY":key,"Accept":"application/json"})

def split_range(payload,symbol,dates):
    if (not isinstance(payload,dict) or payload.get("symbol")!=symbol
        or not isinstance(payload.get("data"),list) or payload.get("sample")
        or payload.get("exchange")!="TWSE" or str(payload.get("timeframe"))!="1"
        or payload.get("sort")!="asc" or payload.get("adjusted") is True
        or payload.get("type") not in (None,"EQUITY")):
        raise q.Blocked("RANGE_METADATA")
    buckets={d:[] for d in dates}
    prev=None
    for bar in payload["data"]:
        try:
            at=datetime.fromisoformat(bar["date"])
            if at.utcoffset() is None:raise ValueError()
            at=at.astimezone(TW)
            if at.date() not in buckets or (prev is not None and at<=prev):raise ValueError()
        except (ValueError,KeyError,TypeError,AttributeError,OverflowError):
            raise q.Blocked("RANGE_UNEXPECTED_DATE_OR_ORDER") from None
        prev=at;buckets[at.date()].append(bar)
    meta={k:v for k,v in payload.items() if k!="data"}
    return {d:{**meta,"data":rows} for d,rows in buckets.items()}

def summarize_block(items,dates):
    result=a.block(items,dates,RULES,CAP)
    # 1R is an additional descriptive control; never replaces frozen R08 candidate.
    previous=r.TARGET_R
    try:
        r.TARGET_R=1.
        result["descriptive_fixed_1r"]={label:r.evaluate(items,RULES,CAP,"confirm_fixed",stress)[0]
                                        for label,stress in (("normal",1.),("double_cost",2.))}
    finally:r.TARGET_R=previous
    result["direction_only_separate_capital_scenarios"]={}
    for side in ("long","short"):
        subset=[replace(x,eligibility=replace(x.eligibility,
                        long_allowed=x.eligibility.long_allowed and side=="long",
                        short_allowed=x.eligibility.short_allowed and side=="short")) for x in items]
        result["direction_only_separate_capital_scenarios"][side]={
            mode:r.evaluate(subset,RULES,CAP,mode)[0] for mode in (a.CONTROL,a.CANDIDATE)}
    return result

def collect(dates,expected,key,out,request=fetch_range,pre=lambda:None,sleep=time.sleep):
    items=[];counts=Counter();observed=0;absent=0;audited=0
    for sym in SYMBOLS:
        pre()
        out["fugle_requests"]+=1
        payload=request(sym,dates,key)
        byday=split_range(payload,sym,dates);del payload
        for day,raw in byday.items():
            check=audit(raw,sym,day)
            counts[check["status"]]+=1
            if check["observed"] is not None and not check.get("invalid"):
                observed+=check["observed"];absent+=check["missing"];audited+=N
            if check["dense_eligible"]:
                try:items.append(parse_fugle_day(raw,expected[sym,day]))
                except (ValueError,KeyError,TypeError,AttributeError,OverflowError):
                    counts["ADAPTER_REJECTED"]+=1
        del byday,raw
        sleep(2.1)
    total=len(dates)*len(SYMBOLS)
    return items,{"expected_stock_days":total,"usable_stock_days":len(items),
                  "expected_minutes":total*N,"observed_minutes":observed,"absent_minutes":absent,
                  "unclassified_minutes":total*N-audited,"statuses":dict(counts),
                  "complete":len(items)==total}

def initial():
    frozen=plan()
    frozen["implementation_sha256"]=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    return {**SAFE,"status":"PLAN_READY_NOT_RUN","plan":frozen,
            "plan_sha256":hashlib.sha256(json.dumps(frozen,sort_keys=True,separators=(",",":")).encode()).hexdigest(),
            "public_requests":0,
            "eligibility_days_verified":0,"fugle_requests":0,"strategy_evaluated":False,
            "blocks":{},"scanner_restore":"NOT_TOUCHED"}

def run(confirmed, out=None, *, public=daily_report, request=fetch_range, now=lambda:datetime.now(TW),
        task=h.ps, beat=h.heartbeat, sleep=time.sleep, guard=h.wait_for_scanner_guard,
        keyreader=q.read_key, keypresent=q.secret_present):
    out=initial() if out is None else out
    if not confirmed:return {**out,"status":"BLOCKED","reason":"CONFIRMATION_REQUIRED"}
    phase="public_eligibility"
    expected={}
    stopped=False
    try:
        # Check all retrospective metadata before touching scanner or key.
        for day in h.DAYS:
            if not h.allowed_window(now()):raise q.Blocked("OUTSIDE_WINDOW")
            out["public_requests"]+=1
            rows=eligibility_report(public(day),day)
            expected.update({(sym,day):e for sym,e in rows.items()})
            out["eligibility_days_verified"]+=1
            if out["eligibility_days_verified"]%10==0:
                print("TWSE quality:",out["eligibility_days_verified"],"/60",flush=True)
            sleep(3.2)
        out["eligibility_basis"]="TWSE_DATED_RETROSPECTIVE_REPORT_ONLY"
        out["eligibility_sha256"]=hashlib.sha256(json.dumps(
            [(s,d.isoformat(),e.long_allowed,e.short_allowed) for (s,d),e in sorted(expected.items())],
            separators=(",",":")).encode()).hexdigest()
        phase="scanner_verification"
        if not h.allowed_window(now()):raise q.Blocked("OUTSIDE_WINDOW")
        before=beat()
        if task("state")!="Running" or not before or before[0]!="V1.09.1-shadow":
            raise q.Blocked("ORIGINAL_RUNNING_VERSION_NOT_VERIFIED")
        phase="pause"
        stopped=True # even an uncertain stop must attempt restore
        task("stop")
        for _ in range(12):
            if task("state")=="Ready":break
            sleep(2)
        else:raise q.Blocked("STOP_NOT_VERIFIED")
        phase="history_and_replay"
        def pre():
            if not h.allowed_window(now()):raise q.Blocked("OUTSIDE_WINDOW")
            h.require_stopped(task)
        with guard(task=task,now=now,sleep=sleep):
            if not keypresent():raise q.Blocked("LOCAL_KEY_UNAVAILABLE")
            sleep(60);pre()
            key=keyreader()
            try:
                datasets=[]
                for label,dates in zip(LABELS[:2],GROUPS[:2]):
                    items,cov=collect(dates,expected,key,out,request,pre,sleep)
                    out["blocks"][label]={"coverage":cov}
                    print(label,"quality:",cov["usable_stock_days"],"/",cov["expected_stock_days"],flush=True)
                    datasets.append((label,dates,items))
                if not all(x["coverage"]["complete"] for x in out["blocks"].values()):
                    out["status"]="BLOCKED_SCREEN_COVERAGE"
                    return out
                for label,dates,items in datasets:
                    out["blocks"][label].update(summarize_block(items,dates))
                datasets.clear();del items
                out["strategy_evaluated"]=True
                if not all(x["pass"] for x in out["blocks"].values()):
                    out["status"]="EXPLORATORY_NO_PROMOTION_FINAL_UNOPENED"
                    return out
                # Final price requests are conditional, not just final computation.
                pre()
                items,cov=collect(GROUPS[2],expected,key,out,request,pre,sleep)
                out["blocks"]["final"]={"coverage":cov}
                if not cov["complete"]:
                    out["status"]="BLOCKED_FINAL_COVERAGE";return out
                out["blocks"]["final"].update(summarize_block(items,GROUPS[2]))
                del items
                out["status"]=("EXPLORATORY_GATES_PASS_REVIEW_REQUIRED" if out["blocks"]["final"]["pass"]
                               else "EXPLORATORY_FINAL_NOT_PASS")
            finally:del key
    except KeyboardInterrupt:
        out["status"]="BLOCKED";out["reason"]="OWNER_INTERRUPTED"
    except q.Blocked as exc:
        reason=str(exc)
        out.update(status="BLOCKED",reason=reason if reason.replace("_","").isalnum() else "LOCAL_BLOCKED",phase=phase)
    except Exception:
        out.update(status="BLOCKED",reason="LOCAL_OR_NETWORK_FAILURE",phase=phase)
    finally:
        if stopped:
            out["scanner_restore"]=h.restore(now(),task=task,beat=beat,sleep=sleep)
            if out["scanner_restore"]!="RUNNING_VERSION_HEARTBEAT_VERIFIED":
                out["status"]="RESTORE_REVIEW_REQUIRED"
    return out

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--run",action="store_true")
    args=p.parse_args(argv)
    out=initial()
    if args.run:
        if sys.platform!="win32":out.update(status="BLOCKED",reason="WINDOWS_REQUIRED")
        elif not h.allowed_window(datetime.now(TW)):out.update(status="BLOCKED",reason="OUTSIDE_WINDOW")
        else:
            print("R10.1: Windows verified Schannel HTTPS for TWSE only; up to 60 public reports and 12 Fugle requests.")
            print("Confirm provider permits personal historical replay, other API clients idle, temporary off-hours pause.")
            print("200000 NTD research-only capital, 35 bps each side illustrative costs; NOT actual account fees.")
            print("No raw storage / order / push. Keep this window open; final data only after screening passes.")
            try:confirmed=input("Type RESEARCH to consent: ").strip()=="RESEARCH"
            except (EOFError,KeyboardInterrupt):confirmed=False
            out=run(confirmed,out)
    # Only aggregate output. No timestamps/price rows or secret output.
    print(json.dumps(out,ensure_ascii=True,allow_nan=False))
    if args.run and out["public_requests"]:
        try:
            dest=Path.cwd()/("Daytrade_R101_Result_"+datetime.now(TW).strftime("%Y%m%d_%H%M%S")+".json")
            with dest.open("x",encoding="utf-8") as f:json.dump(out,f,ensure_ascii=False,allow_nan=False,indent=2)
            print("Aggregate report:",dest.name)
        except OSError:print("Aggregate report not saved; use console output.")
    return 2 if out["status"].startswith(("BLOCKED","RESTORE")) else 0

if __name__=="__main__":raise SystemExit(main())

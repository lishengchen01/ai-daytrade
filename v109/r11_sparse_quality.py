"""R11: same-source cross-resolution integrity and sparse replay readiness.
No performance claims, final-price access, trading, or deployment.
"""
from collections import Counter
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
import argparse, hashlib, json, sys, time, urllib.parse
from v109 import r10_memory_replay as r10
from v109.r06_gap_audit import N, TW, _stamp, _finite
h,q=r10.h,r10.q

POLICY="R11/cross-resolution-readiness-v1"
SLOTS=tuple(range(25,230,10))
LAST_SLOT=N-1-29 # forward horizon must stay inside the scope
HORIZON=29
GROUPS=r10.GROUPS[:2]
SYMBOLS=r10.SYMBOLS
SAFE=dict(policy=POLICY,deploy_allowed=False,raw_saved=False,order_placed=False,
          push_sent=False,strategy_evaluated=False,final_prices_requested=False,
          independent_evidence_verified=False,actual_fill_model=False,
          eligibility_reverified=False)

def plan():
    return {"calendar":h.calendar(),"symbols":list(SYMBOLS),"groups":[20,20],
            "screen_stock_days":160,"timeframes":[1,5],"scope_minutes":N,
            "max_fugle_requests":16,"max_public_requests":0,
            "slots":list(SLOTS),"forward_path_minutes":HORIZON,
            "final_never_requested":True,"missing_minutes_never_filled":True,
            "same_source_is_not_independent":True,"readiness_not_pnl":True}

def fetch_range(symbol,dates,frame,key):
    if symbol not in SYMBOLS or dates not in GROUPS or frame not in (1,5):
        raise q.Blocked("UNPLANNED_REQUEST")
    params={"from":dates[0].isoformat(),"to":dates[-1].isoformat(),
            "timeframe":str(frame),"sort":"asc","fields":"open,high,low,close,volume"}
    return r10.get_json(q.BASE+symbol+"?"+urllib.parse.urlencode(params),
                        {"X-API-KEY":key,"Accept":"application/json"})

def split(payload,symbol,dates,frame):
    if (not isinstance(payload,dict) or payload.get("symbol")!=symbol
        or not isinstance(payload.get("data"),list) or payload.get("sample")
        or payload.get("exchange")!="TWSE" or str(payload.get("timeframe"))!=str(frame)
        or payload.get("sort")!="asc" or payload.get("adjusted") not in (None,False)
        or payload.get("type") not in (None,"EQUITY")):
        raise q.Blocked("RANGE_METADATA")
    buckets={d:{} for d in dates}
    prev=None
    for bar in payload["data"]:
        try:
            at=_stamp(bar["date"])
            i=(at.hour*60+at.minute)-540
            if (at.date() not in buckets or (prev is not None and at<=prev)
                or not (0<=i<265 or i==270) or i%frame):
                raise ValueError()
            o,hi,lo,c,v=(bar[k] for k in ("open","high","low","close","volume"))
            if not all(_finite(x) for x in (o,hi,lo,c,v)) or not (
                    0<lo<=min(o,c)<=max(o,c)<=hi and v>0 and float(v).is_integer()):
                raise ValueError()
            # Parse numbers without tolerance or inferred volume conversions.
            vals=tuple(Decimal(str(x)) for x in (o,hi,lo,c,v))
        except (ValueError,KeyError,TypeError,AttributeError,OverflowError):
            raise q.Blocked("RANGE_INVALID_ROW_OR_ALIGNMENT") from None
        prev=at
        if i<N:buckets[at.date()][i]=vals
    return buckets

def audit_day(one,five):
    """Keep all minutes in the denominator. Reconciliation is hypothesis only."""
    states={}
    windows=Counter()
    for i in range(0,N,5):
        rows=[one[j] for j in range(i,i+5) if j in one]
        f=five.get(i)
        if rows and f is not None:
            agg=(rows[0][0],max(x[1] for x in rows),min(x[2] for x in rows),
                 rows[-1][3],sum(x[4] for x in rows))
            state="MATCH" if agg==f else "CONFLICT"
        elif rows or f is not None:state="CONFLICT"
        else:state="BOTH_ABSENT"
        windows[state]+=1
        for j in range(i,i+5):
            states[j]=("CONFLICT" if state=="CONFLICT" else
                       "OBSERVED" if j in one else
                       "NO_TRADE_CANDIDATE" if state=="MATCH" else "UNRESOLVED")
    return states,windows

def readiness(states,one):
    """Fixed 21 opportunities per method/day; no selection by future prices.
    This checks data paths, not signals, fills, or probable P&L.
    """
    out={}
    events=sorted(one)
    for mode in ("clock","event"):
        counts=Counter()
        for k in SLOTS:
            # Compare 25th-offset opportunity by clock vs observed event index.
            i=k if mode=="clock" else events[k] if k<len(events) else None
            if i is None or i>LAST_SLOT:
                counts["opportunity_absent_or_late"]+=1;continue
            history=(list(range(i-14,i+1)) if mode=="clock"
                     else events[k-14:k+1])
            # Unverified gaps within event history cannot be used as proof
            # of an intact trade sequence.
            if any(states[j]!="OBSERVED" for j in range(history[0],i+1)):
                counts["history_unverified"]+=1;continue
            if states[i+1]!="OBSERVED":
                counts["next_minute_unverified"]+=1;continue
            if any(states[j]!="OBSERVED" for j in range(i+1,i+HORIZON+1)):
                counts["forward_path_unverified"]+=1;continue
            counts["dense_path_available"]+=1
        out[mode]=counts
    return out

def summarize_pair(one,five):
    states,windows=audit_day(one,five)
    counts=Counter(states.values())
    counts["observed_raw"]=len(one)
    counts["absent_raw"]=N-len(one)
    counts["stock_days"]=1
    counts["dense_crosschecked_days"]=int(counts["OBSERVED"]==N)
    return counts,windows,readiness(states,one)

def collect(dates,key,out,request,pre,sleep):
    counts=Counter();windows=Counter();paths={"clock":Counter(),"event":Counter()}
    for sym in SYMBOLS:
        levels={}
        for frame in (1,5):
            pre()
            out["fugle_requests"]+=1
            levels[frame]=split(request(sym,dates,frame,key),sym,dates,frame)
            sleep(2.1)
        for d in dates:
            c,w,p=summarize_pair(levels[1][d],levels[5][d])
            counts.update(c);windows.update(w)
            for method in paths:paths[method].update(p[method])
        del levels
    return {"expected_stock_days":len(SYMBOLS)*len(dates),
            "expected_minutes":len(SYMBOLS)*len(dates)*N,
            "coverage":dict(counts),"windows":dict(windows),
            "opportunities_each_method":len(SYMBOLS)*len(dates)*len(SLOTS),
            "path_readiness":{m:dict(c) for m,c in paths.items()}}

def initial():
    frozen=plan()
    frozen["implementation_sha256"]=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    return {**SAFE,"status":"PLAN_READY_NOT_RUN","plan":frozen,
            "plan_sha256":hashlib.sha256(json.dumps(frozen,sort_keys=True,separators=(",",":")).encode()).hexdigest(),
            "fugle_requests":0,"public_requests":0,"blocks":{},"scanner_restore":"NOT_TOUCHED"}

def run(confirmed,out=None,*,request=fetch_range,now=lambda:datetime.now(TW),
        task=h.ps,beat=h.heartbeat,sleep=time.sleep,guard=h.wait_for_scanner_guard,
        keyreader=q.read_key,keypresent=q.secret_present):
    out=initial() if out is None else out
    if not confirmed:return {**out,"status":"BLOCKED","reason":"CONFIRMATION_REQUIRED"}
    stopped=False
    phase="scanner_verification"
    try:
        if not h.allowed_window(now()):raise q.Blocked("OUTSIDE_WINDOW")
        before=beat()
        if task("state")!="Running" or not before or before[0]!="V1.09.1-shadow":
            raise q.Blocked("ORIGINAL_RUNNING_VERSION_NOT_VERIFIED")
        phase="pause";stopped=True;task("stop")
        for _ in range(12):
            if task("state")=="Ready":break
            sleep(2)
        else:raise q.Blocked("STOP_NOT_VERIFIED")
        phase="cross_resolution_audit"
        def pre():
            if not h.allowed_window(now()):raise q.Blocked("OUTSIDE_WINDOW")
            h.require_stopped(task)
        with guard(task=task,now=now,sleep=sleep):
            if not keypresent():raise q.Blocked("LOCAL_KEY_UNAVAILABLE")
            sleep(60);pre();key=keyreader()
            try:
                for label,dates in zip(r10.LABELS[:2],GROUPS):
                    out["blocks"][label]=collect(dates,key,out,request,pre,sleep)
                    print(label,"cross-resolution audit completed",flush=True)
                out["status"]="QUALITY_AUDITED_REVIEW_REQUIRED"
            finally:del key
    except KeyboardInterrupt:out.update(status="BLOCKED",reason="OWNER_INTERRUPTED",phase=phase)
    except q.Blocked as exc:
        reason=str(exc)
        out.update(status="BLOCKED",reason=reason if reason.replace("_","").isalnum() else "LOCAL_BLOCKED",phase=phase)
    except Exception:out.update(status="BLOCKED",reason="LOCAL_OR_NETWORK_FAILURE",phase=phase)
    finally:
        if stopped:
            out["scanner_restore"]=h.restore(now(),task=task,beat=beat,sleep=sleep)
            if out["scanner_restore"]!="RUNNING_VERSION_HEARTBEAT_VERIFIED":
                out["status"]="RESTORE_REVIEW_REQUIRED"
    return out

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--run",action="store_true")
    args=p.parse_args(argv);out=initial()
    if args.run:
        if sys.platform!="win32":out.update(status="BLOCKED",reason="WINDOWS_REQUIRED")
        elif not h.allowed_window(datetime.now(TW)):out.update(status="BLOCKED",reason="OUTSIDE_WINDOW")
        else:
            print("R11: up to 16 authorized personal historical requests (1m and 5m). No final dates.")
            print("Confirm provider permits use, other API clients idle, temporary off-hours scanner pause.")
            print("Quality only; no raw files, orders, push or deployment. Keep window open until scanner restore.")
            try:confirmed=input("Type RESEARCH to consent: ").strip()=="RESEARCH"
            except (EOFError,KeyboardInterrupt):confirmed=False
            out=run(confirmed,out)
    print(json.dumps(out,ensure_ascii=True,allow_nan=False))
    if args.run and (out["fugle_requests"] or out["scanner_restore"]!="NOT_TOUCHED"):
        try:
            dest=Path.cwd()/("Daytrade_R11_Result_"+datetime.now(TW).strftime("%Y%m%d_%H%M%S")+".json")
            with dest.open("x",encoding="utf-8") as f:json.dump(out,f,ensure_ascii=False,allow_nan=False,indent=2)
            print("Aggregate report:",dest.name)
        except OSError:print("Aggregate report not saved; use console output.")
    return 2 if out["status"].startswith(("BLOCKED","RESTORE")) else 0

if __name__=="__main__":raise SystemExit(main())

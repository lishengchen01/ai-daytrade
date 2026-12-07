"""Opt-in bounded ETF price-pattern observation. Not a verified trade signal.
No persistence of individual results, push, extra client, or order.
"""
from datetime import datetime,time
from pathlib import Path
import json
from v1071.strategy import TW,candle_time
from v109.independent_m1_research import Bar,Snapshot
from v109.coverage_strategy_study import patterns_snapshot
from v109.etf_pair_study import PRODUCTS

MARKER=Path.home()/".ai-daytrade-private"/"etf-m1-observe.json"
def approved_etf(now,path=MARKER):
    try:
        if not isinstance(now,datetime) or now.utcoffset() is None:return False
        now=now.astimezone(TW)
        if now.weekday()>=5 or not time(9,7)<=now.time()<=time(13,20):return False
        with Path(path).open("rb") as f:raw=f.read(1025)
        if len(raw)>1024:return False
        c=json.loads(raw)
        return c=={"schema":"etf-m1-observe-v1","trading_date":now.date().isoformat(),
                   "mode":"shadow-only","owner_approved":True} and c["owner_approved"] is True
    except (OSError,ValueError,TypeError,UnicodeError):return False

def observe_payload(payload,symbol,slot):
    """Reuse existing closed-bar validation and four pattern definitions.
    No conversion of a real payload into a synthetic fixture.
    """
    from v108.m1_runtime import closed_bars
    if symbol not in PRODUCTS or not isinstance(payload,dict) or payload.get("exchange")!="TWSE":
        raise ValueError("ETF identity not validated")
    p=closed_bars(payload,symbol,slot)
    bars=tuple(Bar(candle_time(b["date"]),b["open"],b["high"],b["low"],b["close"],b["volume"]) for b in p["data"])
    if len(bars)<7 or bars[-1].volume<=0:raise ValueError("insufficient ETF observations")
    g=patterns_snapshot(Snapshot(slot,((1,bars),)))["hypotheses"]
    side=g[0][0] if len(g)==1 else "CONFLICT" if g else "WAIT"
    exposure=("UP" if (side=="LONG")== (PRODUCTS[symbol]>0) else "DOWN") if side in ("LONG","SHORT") else side
    return {"etf_bias":side,"implied_market_exposure":exposure,
            "research_only":True,"push_allowed":False,"place_order":False}

def observe_round(r,grant,authorize=approved_etf):
    """After primary audit/dispatch, spare capacity only; no waiting for ETF.
    Return aggregate technical counts, not symbols, direction, prices or timestamps.
    Reserve eight unused rolling slots for subsequent primary work; not a
    guarantee of next-round capacity. One candle call maximum per ETF.
    """
    from v108.m1_runtime import LIMIT,WINDOW,DEADLINE,Blocked
    result={"etf_observation_enabled":False,"etf_observation_calls":0,
            "etf_observation_valid":0,"etf_observation_invalid":0,
            "etf_observation_skipped":0,"etf_observation_transport_stop":0}
    def allowed():
        return authorize(r.o.wall()) is True and r.o.grant(r.o.wall())==grant
    if not allowed():return result
    result["etf_observation_enabled"]=True
    for i,s in enumerate(PRODUCTS):
        t=r.o.clock()
        windows=[r.o.times]
        native=getattr(r.o.client,"_request_times",None)
        if native is not None:windows.append(native)
        # No call to _wait_capacity when insufficient room. The primary
        # runtime's existing guards remain the ultimate cap.
        if (not allowed() or r.blocked or not r.within() or
            r.requests>=LIMIT-8 or any(sum(t-x<WINDOW for x in w)>=LIMIT-8 for w in windows)
            or min(DEADLINE-(t-r.began),60-(r.o.wall()-r.slot).total_seconds())<12):
            result["etf_observation_skipped"]+=len(PRODUCTS)-i;break
        before=r.requests
        try:
            p=r._call("minute_candles",s)
            observe_payload(p,s,r.slot)
            result["etf_observation_valid"]+=1
        except Blocked:
            result["etf_observation_transport_stop"]+=1
            result["etf_observation_skipped"]+=len(PRODUCTS)-i-1
            break
        except (ValueError,KeyError,TypeError,AttributeError,OverflowError):
            result["etf_observation_invalid"]+=1
        finally:
            result["etf_observation_calls"]+=r.requests-before
    return result

"""Optional owner-run, read-only historical replay; no new Windows install.
Only exclusive, explicitly authorized local session; not automatic service.
Never emits raw response, stock symbols, credentials, or exception details.
"""
from __future__ import annotations
from collections import Counter
from datetime import datetime,time
import argparse
import json
import sys
import time as clock
from v109.attack_defense_replay import Rules,TW,validate_rules
from v109.point_in_time_regime import read_manifest,parse_fugle_day,report

MAX_REQUESTS=150  # bounded pilot / small research subset, not whole-market
MIN_GAP=2.1       # at most 29 calls in any 60 seconds, no retries

def off_hours(now):
    if not isinstance(now,datetime) or now.utcoffset() is None:return False
    t=now.astimezone(TW)
    return t.weekday()>=5 or not (time(8,30)<=t.time()<time(19))

def retrieve(client,expected,*,allowed,monotonic,sleep):
    """Caller MUST hold the existing scanner mutex and confirm all other
    API clients stopped. One provider request per expected symbol-day;
    no retry, no raw persistence, stop transport failure/window change.
    """
    if not expected or len(expected)>MAX_REQUESTS:raise ValueError("request bound")
    days=[];reasons=Counter();attempts=0;previous=None
    for _,e in sorted(expected.items()):
        if not allowed():break
        if previous is not None:
            remaining=MIN_GAP-(monotonic()-previous)
            if remaining>0:sleep(remaining)
            if monotonic()-previous<MIN_GAP-1e-9:break
        if not allowed():break
        previous=monotonic();attempts+=1
        try:
            raw=client.historical_candles(e.symbol,e.day,timeframe="1")
        except Exception:
            reasons["transport_stop"]+=1;break
        try:days.append(parse_fugle_day(raw,e))
        except (ValueError,KeyError,TypeError,OverflowError,AttributeError):
            reasons["unusable_or_incomplete"]+=1
        finally:del raw
    if attempts<len(expected):reasons["unrequested"]=len(expected)-attempts
    return days,{"expected_symbol_days":len(expected),"usable_symbol_days":len(days),
                 "expected_dates":len({e.day for e in expected.values()}),
                 "usable_dates":len({s.eligibility.day for s in days}),
                 "complete_coverage":len(days)==len(expected),"exclusions":dict(reasons),
                 "requests_attempted":attempts,"raw_saved":False,
                 "universe_manifest_independently_verified":False}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--manifest",required=True)
    p.add_argument("--confirm-authorized-point-in-time",action="store_true")
    p.add_argument("--confirm-all-other-api-clients-stopped",action="store_true")
    p.add_argument("--quality-only",action="store_true",help="only data coverage; no replay")
    for k in ("stop-fraction","atr-cap","min-net-rr","entry-bps","exit-bps"):
        p.add_argument("--"+k,type=float)
    for k in ("lookback","max-hold","holdout","final-days"):p.add_argument("--"+k,type=int)
    a=p.parse_args();stage="preflight"
    try:
        if (sys.platform!="win32" or not a.confirm_authorized_point_in_time
            or not a.confirm_all_other_api_clients_stopped or not off_hours(datetime.now(TW))):
            raise ValueError("local authorization/window")
        expected=read_manifest(a.manifest)
        if len(expected)>MAX_REQUESTS:raise ValueError("too many requests")
        if not a.quality_only:
            r=Rules(a.stop_fraction,a.atr_cap,a.lookback,a.min_net_rr,a.max_hold,a.entry_bps,a.exit_bps)
            validate_rules(r)
            n=len({e.day for e in expected.values()})
            if (type(a.holdout) is not int or type(a.final_days) is not int
                or min(a.holdout,a.final_days)<20 or n-a.holdout-a.final_days<20):
                raise ValueError("insufficient planned sample")
        # Same safety boundary as existing historical pilot. Never create or
        # change scheduler tasks; never stop scanner; fail if mutex occupied.
        from v108.shadow_loop import _WindowsSingleton,read_settings
        from v108.key_store import load_key
        from v1071.fugle import FugleClient
        stage="scanner_lock"
        with _WindowsSingleton():
            stage="private_settings";read_settings()
            stage="quota_cooldown";clock.sleep(60)
            if not off_hours(datetime.now(TW)):raise ValueError("window changed")
            stage="protected_key";client=FugleClient(key=load_key())
            stage="historical_read"
            days,q=retrieve(client,expected,allowed=lambda:off_hours(datetime.now(TW)),
                            monotonic=clock.monotonic,sleep=clock.sleep)
            stage="report"
            if a.quality_only:
                result={"status":"QUALITY_ONLY" if q["complete_coverage"] else "BLOCKED_INCOMPLETE_COVERAGE",
                        "coverage":q,"deploy_allowed":False,"push_allowed":False,"place_order":False}
            else:
                result=report(days,r,holdout=a.holdout,final_days=a.final_days,
                              source="authorized_local_unverified",coverage=q)
            del days,client
        print(json.dumps(result,allow_nan=False))
        return 2 if result["status"].startswith("BLOCKED") else 0
    except Exception:
        print(json.dumps({"status":"BLOCKED","stage":stage,"deploy_allowed":False,
                          "push_allowed":False,"place_order":False}))
        return 2
if __name__=="__main__":raise SystemExit(main())

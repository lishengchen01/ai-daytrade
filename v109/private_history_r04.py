"""Optional R04 local-only in-memory pipeline, never the formal scanner.
Reuses R03 bounded acquisition and Windows singleton; does not install,
stop/restart a task, store raw quotes, publish data, or ask for a key.
"""
from __future__ import annotations
from datetime import datetime
import argparse
import json
import sys
import time as clock
from v109.attack_defense_replay import Rules,TW,validate_rules
from v109.point_in_time_regime import read_manifest
from v109.continuation_capital_r04 import Capital,validate_capital,report
from v109.private_history_r03 import MAX_REQUESTS,off_hours,retrieve


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--manifest",required=True)
    p.add_argument("--confirm-authorized-point-in-time",action="store_true")
    p.add_argument("--confirm-all-other-api-clients-stopped",action="store_true")
    p.add_argument("--quality-only",action="store_true")
    for k in ("stop-fraction","atr-cap","min-net-rr","entry-bps","exit-bps",
              "capital","gross-cap","trade-risk"):
        p.add_argument("--"+k,type=float)
    for k in ("lookback","max-hold","holdout","final-days","positions"):
        p.add_argument("--"+k,type=int)
    a=p.parse_args()
    stage="preflight"
    try:
        if (sys.platform!="win32" or not a.confirm_authorized_point_in_time
            or not a.confirm_all_other_api_clients_stopped or not off_hours(datetime.now(TW))):
            raise ValueError("authorization or window")
        expected=read_manifest(a.manifest)
        if len(expected)>MAX_REQUESTS:
            raise ValueError("request bound")
        if not a.quality_only:
            rules=Rules(a.stop_fraction,a.atr_cap,a.lookback,a.min_net_rr,a.max_hold,a.entry_bps,a.exit_bps)
            cap=Capital(a.capital,a.gross_cap,a.trade_risk,a.positions)
            validate_rules(rules);validate_capital(cap)
            dates=len({e.day for e in expected.values()})
            if (type(a.holdout) is not int or type(a.final_days) is not int or
                min(a.holdout,a.final_days,dates-a.holdout-a.final_days)<20):
                raise ValueError("insufficient planned dates")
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
                result=report(days,rules,cap,q,a.holdout,a.final_days)
            del days,client
        print(json.dumps(result,allow_nan=False))
        return 2 if result["status"].startswith("BLOCKED") else 0
    except Exception:
        print(json.dumps({"status":"BLOCKED","stage":stage,"deploy_allowed":False,
                          "push_allowed":False,"place_order":False}))
        return 2

if __name__=="__main__":raise SystemExit(main())

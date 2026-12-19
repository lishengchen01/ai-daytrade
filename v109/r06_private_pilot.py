"""R06 independent quality-only probe: eight new stock-days, no R05 pilot.
Optional owner-run, off-hours only, using original R05 guard/key reader.
Does not stop or restart the scanner; no raw data retention or output.
"""
import argparse
from collections import Counter
from datetime import datetime
import json
import time as clock
import urllib.request, urllib.parse, urllib.error
from v109 import r05_quality_probe as q
from v109.r06_gap_audit import PILOT,N,audit,TW

def fetch(symbol,day,key):
    if (symbol,day) not in PILOT:
        raise q.Blocked("UNPLANNED_REQUEST")
    params={"from":day.isoformat(),"to":day.isoformat(),"timeframe":"1",
            "sort":"asc","fields":"open,high,low,close,volume,average"}
    req=urllib.request.Request(q.BASE+symbol+"?"+urllib.parse.urlencode(params),
            headers={"X-API-KEY":key,"Accept":"application/json"})
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),q.NoRedirect())
    try:
        with opener.open(req,timeout=12) as response:
            raw=response.read(q.MAX_BYTES+1)
            if len(raw)>q.MAX_BYTES:
                raise q.Blocked("RESPONSE_TOO_LARGE")
            return json.loads(raw)
    except urllib.error.HTTPError as exc:
        raise q.Blocked("HTTP_"+str(exc.code)) from None


def run(probe,confirmed,*,now=lambda:datetime.now(TW),guard=q.scanner_guard,
        present=q.secret_present,key_reader=q.read_key,request=fetch,sleep=clock.sleep):
    out={"status":"BLOCKED","source":"Fugle authorized local quality pilot",
         "planned_stock_days":len(PILOT),"expected_minutes":len(PILOT)*N,
         "requests_attempted":0,"responses_audited":0,"dense_stock_days":0,
         "auditable_minutes":0,"observed_minutes":0,"absent_minutes":0,
         "unclassified_minutes":len(PILOT)*N,"gap_counts":{},"quality_statuses":{},
         "invalid_rows":{},"raw_saved":False,"strategy_evaluated":False,"deploy_allowed":False}
    gap=Counter();statuses=Counter();invalid=Counter();stage="local_guard"
    try:
        if probe and not confirmed:
            raise q.Blocked("EXPLICIT_CONFIRMATION_REQUIRED")
        if probe and not q.off_hours(now()):
            raise q.Blocked("OUTSIDE_ALLOWED_WINDOW")
        with guard():
            if not present():
                raise q.Blocked("LOCAL_KEY_UNAVAILABLE")
            if not probe:
                out["status"]="DIAGNOSIS_READY";return out
            stage="cooldown";sleep(60)
            if not q.off_hours(now()):
                raise q.Blocked("OUTSIDE_ALLOWED_WINDOW")
            stage="key";key=key_reader()
            stage="historical_requests"
            for i,(symbol,day) in enumerate(PILOT):
                if i:sleep(2.1)
                if not q.off_hours(now()):
                    raise q.Blocked("OUTSIDE_ALLOWED_WINDOW")
                out["requests_attempted"]+=1
                raw=request(symbol,day,key)
                a=audit(raw,symbol,day)
                del raw
                out["responses_audited"]+=1
                statuses[a["status"]]+=1
                if a["observed"] is not None and not a.get("invalid"):
                    out["auditable_minutes"]+=N
                    out["observed_minutes"]+=a["observed"]
                    out["absent_minutes"]+=a["missing"]
                    out["unclassified_minutes"]-=N
                    gap.update(a["gap_reasons"])
                if a.get("invalid"):invalid.update(a["invalid"])
                out["dense_stock_days"]+=int(a["dense_eligible"])
            del key
            out["status"]="QUALITY_ONLY_COMPLETE" if out["dense_stock_days"]==len(PILOT) else "QUALITY_REVIEW_REQUIRED"
    except q.Blocked as exc:
        out["reason"]=str(exc)
    except Exception:
        out["reason"]="FAILED_AT_"+stage.upper()
    out["gap_counts"]=dict(gap);out["quality_statuses"]=dict(statuses);out["invalid_rows"]=dict(invalid)
    return out


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--probe",action="store_true")
    p.add_argument("--confirm-personal-use-and-other-clients-idle",action="store_true")
    a=p.parse_args()
    result=run(a.probe,a.confirm_personal_use_and_other_clients_idle)
    print(json.dumps(result,allow_nan=False))
    return 0 if result["status"] in ("DIAGNOSIS_READY","QUALITY_ONLY_COMPLETE") else 2

if __name__=="__main__":raise SystemExit(main())

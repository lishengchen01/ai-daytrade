"""R09: independently checked trading calendar, explicit old-history depth
probe. Local owner-only, at most two authorized requests outside pilot/sample
dates. No raw prices, performance evaluation, push, orders or deployment.
"""
from datetime import date, datetime, time as local_time, timedelta
from contextlib import contextmanager, ExitStack
from pathlib import Path
import argparse
import hashlib
import json
import subprocess
import sys
import time
import urllib.request, urllib.parse, urllib.error
from v109 import r05_quality_probe as q
from v109.r06_gap_audit import audit, N, TW

# Dates transcribed from actual TWSE FMTQIK monthly market transaction reports,
# not assumed weekdays or trading returns. Listed equities; no OTC claim.
MONTHS = ((9,(1,2,3,4,7,8,9,10,11,14,15,16,17,18,21,22,23,24,29,30)),
          (10,(1,2,5,6,7,8,12,13,14,15,16,19,20,21,22,27,28,29,30)),
          (11,(2,3,4,5,6,9,10,11,12,13,16,17,18,19,20,23,24,25,26,27,30)))
DAYS = tuple(date(2026,m,d) for m,ds in MONTHS for d in ds)
OLD = date(2026,7,1)
ANCHOR = date(2026,12,11)
SYMBOL = "1101"
TASK = "AI-Daytrade-V108-Shadow"
SAFE = {"policy":"R09/history-entitlement-v2","deploy_allowed":False,
        "strategy_evaluated":False,"raw_saved":False,"order_placed":False,
        "push_sent":False,"old_date_access_verified":False}

def calendar():
    assert len(DAYS)==len(set(DAYS))==60 and DAYS==tuple(sorted(DAYS))
    dates=[d.isoformat() for d in DAYS]
    assert OLD not in DAYS and ANCHOR not in DAYS
    return {"exchange":"TWSE","source":"FMTQIK public monthly transaction dates",
            "calendar_dates":dates,"calendar_sha256":hashlib.sha256("\n".join(dates).encode()).hexdigest(),
            "blocks":[{"from":g[0],"to":g[-1],"dates":len(g)}
                      for g in (dates[:20],dates[20:40],dates[40:])],
            "official_date_count":len(dates),"eligibility_manifest_complete":False,
            "minute_archive_complete":False,"costs_confirmed":False}

def allowed_window(now):
    t=now.astimezone(TW)
    return t.weekday()>=5 or local_time(19)<=t.time()<local_time(23,50)

def fetch(day,key):
    if day not in (OLD,ANCHOR):
        raise q.Blocked("UNPLANNED_REQUEST")
    params={"from":day.isoformat(),"to":day.isoformat(),"timeframe":"1",
            "sort":"asc","fields":"open,high,low,close,volume,average"}
    req=urllib.request.Request(q.BASE+SYMBOL+"?"+urllib.parse.urlencode(params),
                             headers={"X-API-KEY":key,"Accept":"application/json"})
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),q.NoRedirect())
    try:
        with opener.open(req,timeout=12) as resp:
            raw=resp.read(q.MAX_BYTES+1)
            if len(raw)>q.MAX_BYTES:raise q.Blocked("RESPONSE_TOO_LARGE")
            return json.loads(raw)
    except urllib.error.HTTPError as exc:
        raise q.Blocked("HTTP_"+str(exc.code)) from None

def probe(confirmed, *, now=lambda:datetime.now(TW), guard=q.scanner_guard,
          present=q.secret_present, key_reader=q.read_key, request=fetch, sleep=time.sleep,
          pre_request=lambda:None):
    out={**SAFE,"status":"BLOCKED","requests_attempted":0,"results":{},
         "planned_old_date":OLD.isoformat(),"planned_recent_control_date":ANCHOR.isoformat(),
         "official_date_count":len(DAYS),"expected_minutes_per_stock_day":N}
    if not confirmed:
        return {**out,"reason":"EXPLICIT_CONFIRMATION_REQUIRED"}
    try:
        if not allowed_window(now()):raise q.Blocked("OUTSIDE_ALLOWED_WINDOW")
        with guard():
            if not present():raise q.Blocked("LOCAL_KEY_UNAVAILABLE")
            sleep(60)
            if not allowed_window(now()):raise q.Blocked("OUTSIDE_ALLOWED_WINDOW")
            key=key_reader()
            for i,(label,day) in enumerate((("old",OLD),("recent",ANCHOR))):
                if i:sleep(2.1)
                if not allowed_window(now()):raise q.Blocked("OUTSIDE_ALLOWED_WINDOW")
                pre_request()
                out["requests_attempted"]+=1
                try:
                    raw=request(day,key)
                    a=audit(raw,SYMBOL,day);del raw
                    valid=a["status"] in ("DENSE_GRID_COMPLETE","SPARSE_NOT_ADMITTED") and a["observed"]>0
                    out["results"][label]={"date":day.isoformat(),"quality":a["status"],
                        "observed":a["observed"],"missing":a["missing"],
                        "date_verified":valid,"dense":a["dense_eligible"]}
                except q.Blocked as exc:
                    # Only these specific no-data/request failures may still use
                    # a recent anchor. No retries, no bypass of auth/rate limits.
                    if str(exc) not in ("HTTP_400","HTTP_404"):raise
                    out["results"][label]={"date":day.isoformat(),"quality":str(exc),
                                           "date_verified":False,"dense":False}
            del key
    except q.Blocked as exc:
        valid={"SCANNER_BUSY","SCANNER_GUARD_UNAVAILABLE","WINDOWS_REQUIRED","LOCAL_KEY_UNAVAILABLE","LOCAL_KEY_INVALID",
               "OUTSIDE_ALLOWED_WINDOW","RESPONSE_TOO_LARGE","REDIRECT_STOPPED","UNPLANNED_REQUEST",
               "SCANNER_LOCK_TIMEOUT","SCANNER_TASK_NOT_READY","SCANNER_STATE_CHECK_FAILED"}
        reason=str(exc)
        out["reason"]=reason if reason in valid or (reason.startswith("HTTP_") and reason[5:].isdigit()) else "PROBE_BLOCKED"
        return out
    except Exception:
        return {**out,"reason":"LOCAL_OR_NETWORK_FAILURE"}
    old=out["results"]["old"]["date_verified"];recent=out["results"]["recent"]["date_verified"]
    out["old_date_access_verified"]=old
    out["status"]=("OLD_DATE_ACCESS_CONFIRMED_NOT_ARCHIVE" if old else
                   "OLD_DATE_NOT_CONFIRMED_RECENT_OK" if recent else
                   "ENTITLEMENT_INCONCLUSIVE")
    return out

def ps(action):
    # Fixed commands, no credentials or dynamic user input passed to shell.
    task="$t=Get-ScheduledTask -TaskName 'AI-Daytrade-V108-Shadow' -TaskPath '\\';"
    scripts={"state":task+"[string]$t.State",
             "stop":task+"Stop-ScheduledTask -InputObject $t",
             "start":task+"Start-ScheduledTask -InputObject $t"}
    v=subprocess.run(["powershell.exe","-NoProfile","-NonInteractive","-Command",
                      "$ErrorActionPreference='Stop';"+scripts[action]],
                     capture_output=True,text=True,timeout=25,check=False)
    if v.returncode:raise q.Blocked("SCHEDULER_"+action.upper()+"_FAILED")
    return v.stdout.strip()

def heartbeat():
    p=Path.home()/".ai-daytrade-private"/"shadow-v108-status.json"
    if not p.is_file() or p.is_symlink() or p.stat().st_size>2_000_000:return None
    try:
        s=json.loads(p.read_text(encoding="utf-8-sig"))
        dt=datetime.fromisoformat(s["checked_at"])
        if dt.utcoffset() is None:return None
        return (s.get("version"),dt)
    except (OSError,TypeError,ValueError,KeyError,AttributeError):return None

def restore(after, *, task=ps, beat=heartbeat, sleep=time.sleep):
    try:
        state=task("state")
        if state=="Ready":task("start")
        elif state!="Running":return "RESTORE_STATE_UNEXPECTED"
        for _ in range(12):
            state=task("state");h=beat()
            if state=="Running" and h and h[0]=="V1.09.1-shadow" and h[1]>=after:
                return "RUNNING_VERSION_HEARTBEAT_VERIFIED"
            sleep(5)
        return "RESTORE_NOT_VERIFIED"
    except Exception:return "RESTORE_NOT_VERIFIED"

def require_stopped(task):
    # Task Scheduler Ready is necessary but is not sufficient to prove the
    # Python process released its named singleton. A changed task state
    # aborts; never disable triggers or terminate a process.
    try:
        state=task("state")
    except Exception:
        raise q.Blocked("SCANNER_STATE_CHECK_FAILED") from None
    if state!="Ready":
        raise q.Blocked("SCANNER_TASK_NOT_READY")

@contextmanager
def wait_for_scanner_guard(*, task=ps, guard=q.scanner_guard,
                           now=lambda:datetime.now(TW), sleep=time.sleep,
                           monotonic=time.monotonic, max_wait=45.):
    deadline=monotonic()+max_wait
    # An attempt limit also bounds waits if clock or test sleep is abnormal.
    for attempt in range(16):
        if not allowed_window(now()):raise q.Blocked("OUTSIDE_ALLOWED_WINDOW")
        require_stopped(task)
        with ExitStack() as stack:
            try:
                stack.enter_context(guard())
            except q.Blocked as exc:
                if str(exc)!="SCANNER_BUSY":raise
            else:
                # Lock is held by this probe until all requests finish.
                require_stopped(task)
                yield
                return
        remaining=deadline-monotonic()
        if attempt==15 or remaining<=0:break
        sleep(min(3.,remaining))
    raise q.Blocked("SCANNER_LOCK_TIMEOUT")

def pause_and_probe(confirmed, *, now=lambda:datetime.now(TW), task=ps,
                    run=None, beat=heartbeat, sleep=time.sleep):
    """Only the previously confirmed running V1.09.1 task. Always restore.
    Force-closing Python can defeat finally; never run during market hours."""
    out={**SAFE,"status":"BLOCKED","requests_attempted":0,"scanner_restore":"NOT_TOUCHED"}
    if not confirmed:return {**out,"reason":"EXPLICIT_CONFIRMATION_REQUIRED"}
    if not allowed_window(now()):return {**out,"reason":"OUTSIDE_ALLOWED_WINDOW"}
    try:
        h=beat()
        if task("state")!="Running" or not h or h[0]!="V1.09.1-shadow":
            return {**out,"reason":"ORIGINAL_RUNNING_VERSION_NOT_VERIFIED"}
    except Exception:return {**out,"reason":"ORIGINAL_RUNNING_VERSION_NOT_VERIFIED"}
    try:
        task("stop")
        for _ in range(12):
            if task("state")=="Ready":break
            sleep(2)
        else:raise q.Blocked("STOP_NOT_VERIFIED")
        if run is None:
            out=probe(True,now=now,sleep=sleep,
                      guard=lambda:wait_for_scanner_guard(task=task,now=now,sleep=sleep),
                      pre_request=lambda:require_stopped(task))
        else:
            out=run(True)
    except KeyboardInterrupt:
        out={**out,"reason":"OWNER_INTERRUPTED"}
    except Exception:
        out={**out,"reason":"STOP_OR_PROBE_FAILED"}
    finally:
        out["scanner_restore"]=restore(now(),task=task,beat=beat,sleep=sleep)
        if out["scanner_restore"]!="RUNNING_VERSION_HEARTBEAT_VERIFIED":
            out["status"]="RESTORE_REVIEW_REQUIRED"
    return out

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--probe-and-restore",action="store_true")
    a=p.parse_args(argv)
    if not a.probe_and_restore:
        out={**SAFE,**calendar(),"status":"CALENDAR_VERIFIED_ENTITLEMENT_PENDING","requests_attempted":0}
    elif sys.platform!="win32":
        out={**SAFE,"status":"BLOCKED","reason":"WINDOWS_REQUIRED","requests_attempted":0}
    elif not allowed_window(datetime.now(TW)):
        out={**SAFE,"status":"BLOCKED","reason":"OUTSIDE_ALLOWED_WINDOW","requests_attempted":0}
    else:
        print("R09 Preflight2: wait for scanner mutex release, then up to two historical requests. No raw file / order / push.")
        print("Confirm your authorized personal research use, other API clients idle, and temporary pause outside market hours.")
        print("Keep this window open until SCANNER restore status is printed.")
        try:confirmed=input("Type PROBE to consent: ").strip()=="PROBE"
        except (EOFError,KeyboardInterrupt):confirmed=False
        out=pause_and_probe(confirmed)
    print(json.dumps(out,allow_nan=False,ensure_ascii=True))
    return 0 if out["status"] in ("CALENDAR_VERIFIED_ENTITLEMENT_PENDING","OLD_DATE_ACCESS_CONFIRMED_NOT_ARCHIVE") else 2

if __name__=="__main__":raise SystemExit(main())

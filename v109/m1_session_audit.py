"""Read-only M1 history audit. No network, changes, notification or orders."""
from datetime import datetime,date,time,timedelta
from collections import Counter,defaultdict
from v1071.strategy import TW
import json

COMPLETE=frozenset(("completed","m1_early_observation","m1_shadow_completed"))
BLOCKED=frozenset(("blocked_or_error","blocked_or_overrun","m1_early_measurement_blocked","warmup_or_cooldown"))
IGNORE=frozenset(("already_evaluated","busy","outside_or_not_authorized"))

def summarize(lines,day,*,start=time(9,7),end=time(13,20)):
    """Explicit full-session or partial window; counts unique expected slots.
    Old logs use checked_at, not the start minute: proxy, never certification
    of full candidate coverage, true rolling quota or successful delivery.
    Duplicate/conflicting slots are unresolved, not optimistic successes.
    """
    if type(day) is not date or day.weekday()>=5 or not time(9,7)<=start<=end<=time(13,20) or any(t.second or t.microsecond or t.tzinfo for t in (start,end)):
        raise ValueError("explicit weekday minute window required")
    first=datetime.combine(day,start,TW);last=datetime.combine(day,end,TW)
    n=int((last-first).total_seconds()/60)+1
    slots=defaultdict(list);bad=0;ignored=0;legacy=0
    for line in lines:
        try:
            row=json.loads(line)
            if not isinstance(row,dict):raise ValueError()
            if row.get("coverage_mode")!="m1_trial":continue
            raw=row.get("scan_slot") or row["checked_at"]
            ts=datetime.fromisoformat(raw)
            if ts.utcoffset() is None:raise ValueError()
            ts=ts.astimezone(TW)
            slot=ts.replace(second=0,microsecond=0)
            if not first<=slot<=last:continue
            status=row["status"]
            if status in IGNORE:ignored+=1;continue
            if not isinstance(status,str):raise ValueError()
            if "scan_slot" not in row:legacy+=1
            slots[slot].append(status)
        except (ValueError,TypeError,KeyError,AttributeError):
            bad+=1
    counts=Counter();missing=n-len(slots)
    for records in slots.values():
        if len(records)!=1:counts["ambiguous"]+=1
        elif records[0] in COMPLETE:counts["completed_status"]+=1
        elif records[0] in BLOCKED:counts["blocked_status"]+=1
        else:counts["unknown_status"]+=1
    rate=counts["completed_status"]/n
    return {"expected_slots":n,"observed_slots":len(slots),"missing_slots":missing,
            "completed_status_slots":counts["completed_status"],
            "blocked_status_slots":counts["blocked_status"],
            "ambiguous_slots":counts["ambiguous"],"unknown_status_slots":counts["unknown_status"],
            "unparseable_lines":bad,"ignored_status_rows":ignored,
            "legacy_timestamp_rows":legacy,"completed_status_rate":rate,
            "status_proxy_meets_90pct":rate>=.9,
            "full_candidate_coverage_verified":False,"release_approved":False}

if __name__=="__main__":
    import argparse
    from pathlib import Path
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("date",type=date.fromisoformat)
    p.add_argument("files",type=Path,nargs="+")
    a=p.parse_args()
    # Explicit paths, no automatic upload; current and rotated history may
    # both be included. Fail if either requested file cannot be read.
    lines=(line for file in a.files for line in file.read_text(encoding="utf-8-sig").splitlines())
    print(json.dumps(summarize(lines,a.date),indent=2))

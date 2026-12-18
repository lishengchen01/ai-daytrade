"""Read only aggregate local history. No network, credentials, trades or writes."""
from collections import Counter
from datetime import date, datetime, time, timedelta, timezone
import json
from pathlib import Path

TW=timezone(timedelta(hours=8))
ROOT=Path.home()/".ai-daytrade-private"
FIELDS=("qualified_count","push_ready_count","attempted_alerts","notifications_sent",
        "push_skip_owner_price","push_skip_expired","push_skip_reserved_or_sent",
        "push_provider_not_accepted","m1_missing_or_invalid","independent_calls",
        "independent_hit_paths","independent_hit_families","independent_overlap_paths")
COMPLETE={"completed","m1_shadow_completed"}
KNOWN_STATUSES=COMPLETE|{"blocked_or_error","blocked_or_overrun","warmup_or_cooldown",
    "already_evaluated","m1_early_observation","m1_early_measurement_blocked",
    "outside_or_not_authorized","busy"}

def safe_int(v):
    return v if type(v) is int and 0<=v<=100000 else None

def review(rows,day):
    """Latest record per scheduled minute; unknown fields do not become zeros."""
    slots={}
    invalid=0
    for obj in rows:
        try:
            if not isinstance(obj,dict):raise ValueError()
            if obj.get("coverage_mode")!="m1_trial":continue
            stamp=datetime.fromisoformat(obj.get("scan_slot") or obj["checked_at"])
            if stamp.utcoffset() is None:raise ValueError()
            stamp=stamp.astimezone(TW)
            if stamp.date()!=day or not time(9,7)<=stamp.time()<=time(13,20):continue
            key=stamp.replace(second=0,microsecond=0)
            old=slots.get(key)
            if old is not None and old.get("status") in COMPLETE and obj.get("status") not in COMPLETE:continue
            slots[key]=obj
        except (ValueError,TypeError,KeyError,OverflowError):invalid+=1
    status=Counter(x.get("status") if x.get("status") in KNOWN_STATUSES else "unknown" for x in slots.values())
    done=[x for x in slots.values() if x.get("status") in COMPLETE]
    expected=254
    sums={}
    for field in FIELDS:
        vals=[safe_int(x.get(field)) for x in done]
        sums[field]={"sum":sum(v for v in vals if v is not None),"reported":sum(v is not None for v in vals)} if vals and any(v is not None for v in vals) else None
    # Completed minute means scheduler cycle completed; not stock coverage rate.
    return dict(date=day.isoformat(),expected_m1_minutes=expected,observed_slots=len(slots),
        completed_minutes=len(done),not_observed=expected-len(slots),
        completed_vs_expected_pct=round(100*len(done)/expected,1),
        status_counts=dict(status),aggregate=sums,invalid_rows=invalid)

def local_review(day,root=ROOT):
    root=Path(root)
    paths=[root/"shadow-v108-history.previous.jsonl",root/"shadow-v108-history.jsonl"]
    rows=[]; unreadable=0
    for p in paths:
        try:
            if not p.exists():continue
            if p.stat().st_size>3*1024*1024:unreadable+=1;continue
            with p.open(encoding="utf-8") as f:
                for line in f:
                    try:rows.append(json.loads(line))
                    except ValueError:rows.append(None)
        except (OSError,UnicodeError):unreadable+=1
    result=review(rows,day);result["unreadable_files"]=unreadable
    return result

def main():
    import sys
    day=date.fromisoformat(sys.argv[1]) if len(sys.argv)>1 else datetime.now(TW).date()
    print(json.dumps(local_review(day),ensure_ascii=True,separators=(",",":")))

if __name__=="__main__":main()

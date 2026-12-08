"""Bounded owner approval; planned exchange calendar, not live closure feed."""
from datetime import date,datetime,time,timedelta
from pathlib import Path
import json
from v1071.strategy import TW

NAME="m1-standing-opt-in.json"
REVISION="TWSE-2026-2027-checked-20261208"
START=date(2026,12,8)
END=date(2027,3,7)
CLOSED={date(2026,12,25),date(2027,1,1),date(2027,3,1)} | {date(2027,2,d) for d in range(2,11)}
FIELDS={"schema","enabled","start_date","end_date","profile","mode","calendar_revision","owner_approved"}
def planned_closed(day):
    return START<=day<=END and (day.weekday()>=5 or day in CLOSED)

def standing_session(now,path):
    """Return (present, grant). Invalid or disabled marker overrides daily M1.
    Missing marker alone preserves legacy daily behavior. No writes here.
    """
    try:
        with Path(path).open("rb") as f:raw=f.read(2049)
    except FileNotFoundError:return False,None
    except OSError:return True,None
    try:
        if len(raw)>2048:return True,None
        c=json.loads(raw)
        if not isinstance(c,dict) or set(c)!=FIELDS:return True,None
        if (c["schema"]!="m1-standing-v1" or c["enabled"] is not True
            or c["owner_approved"] is not True or c["profile"]!="B"
            or c["mode"]!="private-alerts" or c["calendar_revision"]!=REVISION):
            return True,None
        first,last=(date.fromisoformat(c[k]) for k in ("start_date","end_date"))
        if not START<=first<=last<=END:return True,None
        if not isinstance(now,datetime) or now.utcoffset() is None:return True,None
        now=now.astimezone(TW);day=now.date()
        if not first<=day<=last or planned_closed(day) or not time(9,7)<=now.time()<=time(13,20):
            return True,None
        return True,(day.isoformat(),"B","private-alerts")
    except (ValueError,TypeError,UnicodeError,OverflowError):return True,None

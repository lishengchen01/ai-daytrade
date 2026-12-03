"""Synthetic-only, immutable closed-bar study; no network, push, or order paths.
Timestamp contract: Asia/Taipei minute OPEN, no resampling across sessions.
These independent pattern definitions are hypotheses, not verified trade rules.
"""
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from v1071.strategy import TW, numeric

WIDTHS=(1,5,15,30,60,240)

@dataclass(frozen=True)
class Bar:
    start: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float

@dataclass(frozen=True)
class Snapshot:
    closed_at: datetime
    frames: tuple

    def get(self,width):
        return next((bars for w,bars in self.frames if w==width),())

def build_snapshot(payload, now):
    if not isinstance(payload,dict) or payload.get("sample") is not True:
        raise ValueError("synthetic only")
    if not isinstance(now,datetime) or now.tzinfo is None:
        raise ValueError("aware clock required")
    now=now.astimezone(TW)
    start=now.replace(hour=9,minute=0,second=0,microsecond=0)
    end=start+timedelta(minutes=270)
    if now.weekday()>=5 or not start<=now<=end:
        raise ValueError("normal Taiwan session only")
    cutoff=now.replace(second=0,microsecond=0)
    by_start={}
    for r in payload["data"]:
        t=datetime.fromisoformat(r["date"])
        if t.tzinfo is None: raise ValueError("naive bar")
        t=t.astimezone(TW)
        if t.second or t.microsecond or not start<=t<end:
            raise ValueError("invalid session timestamp")
        if t>=cutoff: continue  # current/future bar cannot contribute
        if t in by_start: raise ValueError("duplicate closed bar")
        o,h,l,c,v=(r[k] for k in ("open","high","low","close","volume"))
        if not all(numeric(x) for x in (o,h,l,c,v)) or not (0<l<=min(o,c)<=max(o,c)<=h and v>=0):
            raise ValueError("invalid OHLCV")
        by_start[t]=Bar(t,o,h,l,c,v)
    count=int((cutoff-start).total_seconds()//60)
    expected=tuple(start+timedelta(minutes=i) for i in range(count))
    if set(by_start)!=set(expected):
        raise ValueError("closed minutes incomplete; no invented bars")
    m1=tuple(by_start[t] for t in expected)
    frames=[]
    for width in WIDTHS:
        grouped=[]
        for i in range(0,len(m1)-width+1,width):
            g=m1[i:i+width]
            grouped.append(Bar(g[0].start,g[0].open,max(x.high for x in g),
                               min(x.low for x in g),g[-1].close,sum(x.volume for x in g)))
        frames.append((width,tuple(grouped)))
    return Snapshot(cutoff,tuple(frames))

def evaluate(snapshot):
    """One fixed snapshot shared by two independent pattern families.
    Direction is only a research hypothesis; no live payload or trade plan.
    Opening range uses first 5 complete M1; rolling range uses prior 5 M1.
    Each requires a fresh crossing, not a repeated beyond-boundary close.
    """
    if not isinstance(snapshot,Snapshot):raise ValueError("snapshot required")
    m=snapshot.get(1)
    hits=[]
    if len(m)>=6:
        latest,prev=m[-1],m[-2]
        for name,window in (("opening_range_breakout",m[:5]),
                            ("rolling_structure_breakout",m[-6:-1])):
            high=max(b.high for b in window); low=min(b.low for b in window)
            if high<=low:continue
            if prev.close<=high<latest.close:
                hits.append((name,"LONG"))
            if prev.close>=low>latest.close:
                hits.append((name,"SHORT"))
    # Retain overlapping path evidence but collapse same bar/same side as
    # one hypothesis. Across-bar and cross-restart dedup are separate work.
    hypotheses=tuple((side,tuple(name for name,d in hits if d==side))
                     for side in ("LONG","SHORT") if any(d==side for _,d in hits))
    return {"sample":True,"direction":"WAIT","research_grade":"B",
            "closed_at":snapshot.closed_at.isoformat(),"hypotheses":hypotheses,
            "push_allowed":False,"trade_action_enabled":False,"place_order":False}

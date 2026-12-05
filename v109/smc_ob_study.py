"""Synthetic-only D1/H1 sweep-and-reclaim + M5 order-block hypothesis.
No network, live signal, push, execution, position sizing, or performance claim.
All comparisons use completed bars. An order block is a defined price pattern,
not proof of institutional orders or stops being executed.
"""
from datetime import date, timedelta
from v1071.strategy import numeric
from v109.independent_m1_research import build_snapshot
from v109.coverage_strategy_study import patterns_snapshot

NAME="smc_sweep_ob_retest"
MAX_RETEST_BARS=6

def previous_weekday(day):
    d=day-timedelta(days=1)
    while d.weekday()>=5:
        d-=timedelta(days=1)
    return d

def daily_pair(payload, today):
    # Explicit synthetic contract: exactly two preceding weekday bars.
    # No inferred holiday, partial D1, or real-data acceptance.
    if not isinstance(payload,dict) or payload.get("sample") is not True:
        raise ValueError("synthetic daily fixture required")
    rows=payload.get("data")
    if not isinstance(rows,list) or len(rows)!=2:
        raise ValueError("two completed daily bars required")
    yesterday=previous_weekday(today)
    expected=(previous_weekday(yesterday),yesterday)
    for row,day in zip(rows,expected):
        if not isinstance(row,dict) or row.get("date")!=day.isoformat():
            raise ValueError("unexpected daily date")
        values=tuple(row.get(k) for k in ("open","high","low","close"))
        if not all(numeric(x) for x in values):
            raise ValueError("invalid daily OHLC")
        o,h,l,c=values
        if not 0<l<=min(o,c)<=max(o,c)<=h:
            raise ValueError("invalid daily range")
    return rows

def sweep(ref_hi,ref_lo,hi,lo,close):
    # Ambiguous outside bars sweeping both boundaries are not directional.
    if lo<ref_lo and hi>ref_hi:
        return 0
    if lo<ref_lo<close<=ref_hi:
        return 1
    if hi>ref_hi>close>=ref_lo:
        return -1
    return 0

def hypothesis(snap,daily):
    pair=daily_pair(daily,snap.closed_at.date())
    prev,last=pair
    d=sweep(prev["high"],prev["low"],last["high"],last["low"],last["close"])
    h=snap.get(60); m=snap.get(5)
    if not d or len(h)<2 or not m:
        return None
    # Latest completed H1 only, so old setup expires at next H1 close.
    ref,trigger=h[-2:]
    if sweep(ref.high,ref.low,trigger.high,trigger.low,trigger.close)!=d:
        return None
    after=trigger.start+timedelta(minutes=60)
    bars=tuple(b for b in m if b.start>=after)
    # Emit only at a new M5 close, not on each intervening M1 scan.
    if len(bars)<5 or bars[-1].start+timedelta(minutes=5)!=snap.closed_at:
        return None
    # First displacement after three completed M5 bars; most recent opposite
    # candle within that three-bar window defines the OB's whole range.
    # This is an initial quantification, not a validated video parameter.
    for i in range(3,len(bars)-1):
        b=bars[i]; prior=bars[i-3:i]; p=prior[-1]
        if d==1:
            edge=max(x.high for x in prior)
            crosses=p.close<=edge<b.close and b.close>b.open
        else:
            edge=min(x.low for x in prior)
            crosses=p.close>=edge>b.close and b.close<b.open
        if not crosses:
            continue
        ob=next((x for x in reversed(prior) if d*(x.close-x.open)<0),None)
        if ob is None or ob.high<=ob.low:
            continue
        # Only first eligible displacement; first later touch consumes it,
        # even if rejected. No same-bar retest, late retest, or repeated hit.
        for j,r in enumerate(bars[i+1:i+1+MAX_RETEST_BARS],start=i+1):
            if (d==1 and r.low<ob.low) or (d==-1 and r.high>ob.high):
                return None
            touches=r.low<=ob.high and r.high>=ob.low
            if not touches:
                continue
            valid=(r.close>ob.high if d==1 else r.close<ob.low)
            if valid and j==len(bars)-1:
                return {"side":"LONG" if d==1 else "SHORT",
                        "h1_sweep_at":after.isoformat(),
                        "ob_at":ob.start.isoformat(),
                        "displacement_at":(b.start+timedelta(minutes=5)).isoformat(),
                        "retest_at":snap.closed_at.isoformat()}
            return None
        return None
    return None

def study(payload,daily,now):
    """One validated snapshot, five independent paths, grouped by side.
    Grouping is per snapshot only; existing durable live dedup is untouched.
    """
    return study_snapshot(build_snapshot(payload,now),daily)

def study_snapshot(snap,daily):
    base=patterns_snapshot(snap)
    event=hypothesis(snap,daily)
    hits={side:list(names) for side,names in base["hypotheses"]}
    if event:
        hits.setdefault(event["side"],[]).append(NAME)
    return {**base,"hypotheses":tuple((s,tuple(dict.fromkeys(hits[s]))) for s in ("LONG","SHORT") if s in hits),
            "smc_event":event,"sample":True,"direction":"WAIT",
            "push_allowed":False,"trade_action_enabled":False,"place_order":False}

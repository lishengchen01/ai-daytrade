"""Live-input price-pattern observation only; never changes stock admission.
Six stock-local paths reuse existing pattern logic. Three context-dependent
paths are explicitly unavailable until their real inputs are verified.
"""
from datetime import timedelta
from v1071.strategy import candle_time,numeric
from v109.independent_m1_research import Bar,Snapshot
from v109.coverage_strategy_study import patterns_snapshot
from v109.extended_patterns import ExtraRules,extra_available
from v109.final_patterns import FinalRules,final_available

# Initial research parameters, not calibrated or live admission thresholds.
EXTRA=ExtraRules(5,.005,4,.01)
FINAL=FinalRules(8,.2,.5,5)

def inspect_bars(payload,symbol,slot):
    if not isinstance(payload,dict) or payload.get("symbol")!=symbol or payload.get("date")!=slot.date().isoformat() or payload.get("timeframe") not in (1,"1") or payload.get("sample") or not isinstance(payload.get("data"),list):
        raise ValueError("metadata")
    start=slot.replace(hour=9,minute=0,second=0,microsecond=0)
    by={}
    for b in payload["data"]:
        t=candle_time(b["date"])
        if t.second or t.microsecond or not start<=t<=slot:raise ValueError("timestamp")
        if t==slot:continue
        if t in by:raise ValueError("duplicate")
        o,h,l,c,v=(b[k] for k in ("open","high","low","close","volume"))
        if not all(numeric(x) for x in (o,h,l,c,v)) or not 0<l<=min(o,c)<=max(o,c)<=h or v<0:raise ValueError("ohlcv")
        by[t]=Bar(t,o,h,l,c,v)
    opening=tuple(start+timedelta(minutes=i) for i in range(5))
    expected=tuple(start+timedelta(minutes=i) for i in range(int((slot-start).total_seconds()/60)))
    suffix=[]
    t=slot-timedelta(minutes=1)
    while t in by:
        suffix.append(by[t]);t-=timedelta(minutes=1)
    suffix=tuple(reversed(suffix))
    missing=set(expected)-set(by)
    return by,opening,suffix,{
        "missing_opening":bool(missing.intersection(opening)),
        "missing_latest":bool(expected and expected[-1] in missing),
        "missing_internal":bool(missing-set(opening)-set(expected[-1:])),
        "full_session":not missing,
    }

def research(payload,symbol,slot):
    by,opening,suffix,flags=inspect_bars(payload,symbol,slot)
    hits={"LONG":set(),"SHORT":set()}
    available=set()
    def add(groups,allowed):
        for side,names in groups:
            hits[side].update(n for n in names if n in allowed)
    def snap(rows):return Snapshot(slot,((1,rows),))
    if len(suffix)>=6:
        local={"rolling_structure_breakout"}
        if len(suffix)>=7:local.add("relative_volume_breakout")
        if flags["full_session"] and len(suffix)>=7:local.add("bar_vwap_pullback")
        available.update(local)
        add(patterns_snapshot(snap(suffix))["hypotheses"],local)
    if len(suffix)>=2 and all(t in by for t in opening) and suffix[-2].start>=opening[-1]:
        # Only the opening-range path uses this deliberately non-contiguous
        # view. It depends exactly on the first five and latest two bars.
        rows=tuple(by[t] for t in sorted(set(opening)|{b.start for b in suffix[-2:]}))
        if len(rows)>=6:
            local={"opening_range_breakout"};available.update(local)
            add(patterns_snapshot(snap(rows))["hypotheses"],local)
    if len(suffix)>=EXTRA.trend_window+3:
        local={"trend_pullback_resume"};available.update(local)
        for side,n in extra_available(snap(suffix),None,EXTRA):
            if n in local:hits[side].add(n)
    if len(suffix)>=FINAL.range_window+1:
        local={"range_mean_reversion"};available.update(local)
        for side,n in final_available(snap(suffix),None,None,FINAL):
            if n in local:hits[side].add(n)
    return {**flags,"available":tuple(sorted(available)),
            "hypotheses":tuple((s,tuple(sorted(v))) for s,v in hits.items() if v),
            "context_unavailable":("smc_sweep_ob_retest","relative_strength_cross","sector_rank_rotation"),
            "push_allowed":False,"place_order":False}

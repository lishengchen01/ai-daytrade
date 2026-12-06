"""Two additional fixture-only hypotheses, not live admission gates."""
from dataclasses import dataclass
from v1071.strategy import numeric
from v109.independent_m1_research import build_snapshot,Snapshot

EXTRA_PATHS=("relative_strength_cross","trend_pullback_resume")

@dataclass(frozen=True)
class ExtraRules:
    relative_window:int
    relative_threshold:float
    trend_window:int
    min_trend_fraction:float

def validate_rules(r):
    if (type(r) is not ExtraRules or type(r.relative_window) is not int
        or not 2<=r.relative_window<=120 or type(r.trend_window) is not int
        or not 3<=r.trend_window<=120 or not numeric(r.relative_threshold)
        or not numeric(r.min_trend_fraction)
        or not 0<r.relative_threshold<1 or not 0<r.min_trend_fraction<1):
        raise ValueError("explicit fixture thresholds required")

def extra_patterns(stock,benchmark,r):
    if not isinstance(benchmark,Snapshot):raise ValueError("validated benchmark required")
    return extra_available(stock,benchmark,r)

def extra_available(stock,benchmark,r):
    """Both directions; relative returns use synchronized closed M1 bars.
    Pullback uses a prior monotonic trend, two countertrend closes and
    first resumption close, not a range breakout or VWAP touch.
    """
    validate_rules(r)
    if not isinstance(stock,Snapshot) or (benchmark is not None and not isinstance(benchmark,Snapshot)):
        raise ValueError("validated snapshots required")
    m=stock.get(1); b=benchmark.get(1) if benchmark is not None else ()
    if benchmark is not None and (stock.closed_at!=benchmark.closed_at or tuple(x.start for x in m)!=tuple(x.start for x in b)):
        raise ValueError("unaligned benchmark")
    hits=[]
    w=r.relative_window
    if benchmark is not None and len(m)>=w+2:
        def excess(i):
            return m[i].close/m[i-w].close-b[i].close/b[i-w].close
        last,prior=excess(-1),excess(-2)
        if prior<=r.relative_threshold<last and m[-1].close>m[-2].close:
            hits.append(("LONG",EXTRA_PATHS[0]))
        if prior>=-r.relative_threshold>last and m[-1].close<m[-2].close:
            hits.append(("SHORT",EXTRA_PATHS[0]))
    w=r.trend_window
    if len(m)>=w+3:
        trend=[x.close for x in m[-w-3:-3]]
        peak=trend[-1];p,q,z=(x.close for x in m[-3:])
        for d,side in ((1,"LONG"),(-1,"SHORT")):
            if (all(d*(y-x)>0 for x,y in zip(trend,trend[1:]))
                and d*(peak/trend[0]-1)>=r.min_trend_fraction
                and d*(p-peak)<0 and d*(q-p)<0
                and d*(q-trend[0])>0 and d*(z-p)>0 and d*(z-peak)<=0):
                hits.append((side,EXTRA_PATHS[1]))
    return tuple(hits)

def study_extra(payload,benchmark,now,r):
    return {"sample":True,"direction":"WAIT","push_allowed":False,"place_order":False,
            "hypotheses":extra_patterns(build_snapshot(payload,now),build_snapshot(benchmark,now),r)}

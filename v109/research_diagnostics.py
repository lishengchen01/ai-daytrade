"""Offline research diagnostics; no market fetch, live gate or weight change."""
from itertools import combinations
from v1071.strategy import numeric
from v109.shared_replay import PATHS
from v109.independent_m1_research import build_snapshot

def regime(payload,now,*,trend_min,volatility_min,window=20):
    """Fixture-only trailing closed M1 price efficiency and range/price.
    Directional efficiency is signed net close change / total absolute
    close changes. Volatility is mean high-low range / close, not ATR.
    Thresholds are explicit hypotheses; no strategy is blocked or ranked.
    """
    if (not numeric(trend_min) or not numeric(volatility_min)
        or not 0<trend_min<=1 or not 0<volatility_min<1
        or type(window) is not int or not 2<=window<=270):
        raise ValueError("explicit valid research thresholds required")
    m=build_snapshot(payload,now).get(1)
    if len(m)<window:return {"trend":"unknown","volatility":"unknown","sample":True}
    m=m[-window:]
    change=m[-1].close-m[0].close
    distance=sum(abs(b.close-a.close) for a,b in zip(m,m[1:]))
    efficiency=change/distance if distance else 0.
    mean_range=sum((b.high-b.low)/b.close for b in m)/len(m)
    return {"trend":"up" if efficiency>=trend_min else "down" if efficiency<=-trend_min else "range",
            "volatility":"high" if mean_range>=volatility_min else "low",
            "efficiency":efficiency,"mean_range_fraction":mean_range,"sample":True}

def overlap(events,*,paths=PATHS):
    """Same symbol, same closed-bar, same direction events only.
    Explicit empty events are not signals. Missing data are not inferred.
    Jaccard and exclusive contribution count observed event sets, not profits.
    """
    if not isinstance(events,dict):raise ValueError("event map required")
    if not isinstance(paths,tuple) or not paths or len(paths)!=len(set(paths)):raise ValueError("unique paths required")
    sets={p:set() for p in paths}; conflicts=0; covered=set()
    for i,groups in events.items():
        if type(i) is not int or i<1 or not isinstance(groups,(tuple,list)):
            raise ValueError("invalid event")
        sides=set()
        for side,names in groups:
            if side not in ("LONG","SHORT") or side in sides or not isinstance(names,(tuple,list)) or not names or len(names)!=len(set(names)) or not set(names)<=set(paths):
                raise ValueError("invalid or duplicate side/path")
            sides.add(side);key=(i,side);covered.add(key)
            for p in names:sets[p].add(key)
        conflicts+=len(sides)>1
    pairs={}
    for a,b in combinations(paths,2):
        x,y=sets[a],sets[b];union=x|y;shared=x&y
        pairs[a+"|"+b]={"shared":len(shared),"union":len(union),
                        "jaccard":len(shared)/len(union) if union else None,
                        "a_in_b":len(shared)/len(x) if x else None,
                        "b_in_a":len(shared)/len(y) if y else None}
    return {"event_sides":len(covered),"conflicting_bars":conflicts,
            "paths":{p:{"events":len(s),"exclusive":len(s-set().union(*(v for q,v in sets.items() if q!=p)))} for p,s in sets.items()},
            "pairs":pairs,"sample":True}

def chronological_split(session_dates,*,train_count):
    """Explicit, ordered whole-session fixture split; no random shuffle.
    This is a partition, not evidence that models were trained or validated.
    """
    from datetime import date
    if (not isinstance(session_dates,(tuple,list)) or
        any(type(d) is not date for d in session_dates) or
        list(session_dates)!=sorted(set(session_dates)) or
        type(train_count) is not int or not 0<train_count<len(session_dates)):
        raise ValueError("unique ordered sessions and explicit split required")
    return {"train":tuple(session_dates[:train_count]),"holdout":tuple(session_dates[train_count:])}

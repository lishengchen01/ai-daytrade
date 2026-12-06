"""Two additional offline pattern hypotheses, not production signals."""
from dataclasses import dataclass
from v1071.strategy import numeric
from v109.independent_m1_research import Snapshot,build_snapshot

FINAL_PATHS=("range_mean_reversion","sector_rank_rotation")

@dataclass(frozen=True)
class FinalRules:
    range_window:int
    edge_fraction:float
    max_efficiency:float
    sector_window:int

def validate_final(r):
    if (type(r) is not FinalRules or type(r.range_window) is not int or not 4<=r.range_window<=120
        or type(r.sector_window) is not int or not 2<=r.sector_window<=120
        or not numeric(r.edge_fraction) or not 0<r.edge_fraction<.5
        or not numeric(r.max_efficiency) or not 0<=r.max_efficiency<1):
        raise ValueError("explicit research thresholds required")

def sector_snapshots(payloads,now):
    if (not isinstance(payloads,dict) or not 3<=len(payloads)<=20
        or any(not isinstance(k,str) or not k.startswith("fixture-") for k in payloads)):
        raise ValueError("three to twenty synthetic sector series required")
    return {k:build_snapshot(p,now) for k,p in payloads.items()}

def final_patterns(stock,sectors,target,r):
    if sectors is None:raise ValueError("sector context required")
    return final_available(stock,sectors,target,r)

def final_available(stock,sectors,target,r):
    """Inside-range reversal (no sweep/breakout) or sector rank transition.
    Sector series are independent fixture inputs, not inferred from stock.
    Ties at the leading/lagging edge are ambiguous, not trading evidence.
    """
    validate_final(r)
    if not isinstance(stock,Snapshot) or (sectors is not None and (not isinstance(sectors,dict) or target not in sectors or len(sectors)<3)):
        raise ValueError("stock and sector context required")
    m=stock.get(1);times=tuple(b.start for b in m)
    if sectors is not None and any(not isinstance(s,Snapshot) or s.closed_at!=stock.closed_at or tuple(b.start for b in s.get(1))!=times for s in sectors.values()):
        raise ValueError("unaligned sector context")
    hits=[];w=r.range_window
    if len(m)>=w+1:
        prior=m[-w-1:-1];last=m[-1]
        lo=min(x.low for x in prior);hi=max(x.high for x in prior)
        distance=sum(abs(b.close-a.close) for a,b in zip(prior,prior[1:]))
        efficiency=abs(prior[-1].close-prior[0].close)/distance if distance else 0.
        lower=lo+(hi-lo)*r.edge_fraction;upper=hi-(hi-lo)*r.edge_fraction
        # Stay within the established range, reject two-sided touches.
        if hi>lo and efficiency<=r.max_efficiency and lo<=last.low<=last.high<=hi:
            if last.low<=lower<last.close<(lo+hi)/2 and last.high<upper and last.close>last.open and prior[-1].close<=lower:
                hits.append(("LONG",FINAL_PATHS[0]))
            if last.high>=upper>last.close>(lo+hi)/2 and last.low>lower and last.close<last.open and prior[-1].close>=upper:
                hits.append(("SHORT",FINAL_PATHS[0]))
    w=r.sector_window
    if sectors is not None and len(m)>=w+2:
        def returns(i):
            return {k:s.get(1)[i].close/s.get(1)[i-w].close-1 for k,s in sectors.items()}
        old,new=returns(-2),returns(-1)
        for d,side in ((1,"LONG"),(-1,"SHORT")):
            def leader(values):
                return all(d*(values[target]-v)>0 for k,v in values.items() if k!=target)
            if (not leader(old) and leader(new) and d*new[target]>0 and d*(m[-1].close-m[-2].close)>0):
                hits.append((side,FINAL_PATHS[1]))
    return tuple(hits)

"""Offline synthetic-only coverage and independent pattern comparison.
Never called by the live scanner. No provider, account, network, push or order.
"""
from dataclasses import dataclass
from v109.independent_m1_research import build_snapshot, evaluate

@dataclass(frozen=True)
class FixturePool:
    ranked: tuple
    sample: bool = True

def plan(pool, minute_index, *, faster=False):
    """Same five anchors + at most two extras, rotate extras every minute
    instead of every five minutes. No increase in planned per-round width.
    Input ranking is a fixture, not actual market candidates.
    """
    if type(pool) is not FixturePool or pool.sample is not True:
        raise ValueError("synthetic fixture only")
    if type(minute_index) is not int or minute_index < 0:
        raise ValueError("invalid minute")
    ranked=pool.ranked
    if (type(ranked) is not tuple or len(ranked)>10000
        or any(type(x) is not str or not x.startswith("fixture-") for x in ranked)
        or len(set(ranked))!=len(ranked)):
        raise ValueError("invalid fixture pool")
    extras=ranked[5:]
    if not extras:
        return ranked[:5]
    slot=minute_index if faster else minute_index//5
    return ranked[:5]+tuple(extras[(2*slot+i)%len(extras)] for i in range(min(2,len(extras))))

def compare(pool, minutes, blocked=()):
    """Same externally supplied blocked-minute mask for both plans.
    Planned visits are NOT completed live scans or provider-call counts.
    """
    if type(minutes) is not int or not 1<=minutes<=254:
        raise ValueError("invalid session length")
    if any(type(i) is not int or not 0<=i<minutes for i in blocked):
        raise ValueError("invalid blocked minute")
    blocked=set(blocked)
    result={}
    for name,faster in (("five_minute_rotation",False),("one_minute_rotation",True)):
        seen=set(); visits=0; max_width=0
        for i in range(minutes):
            p=plan(pool,i,faster=faster)
            if i in blocked:continue
            seen.update(p);visits+=len(p);max_width=max(max_width,len(p))
        result[name]={"unique_planned":len(seen),"planned_visits":visits,
                      "max_width":max_width,"unvisited":len(pool.ranked)-len(seen)}
    return result

def patterns(payload, now):
    """Research hypotheses, independent of opening gap and peer agreement.
    VWAP here is a bar typical-price approximation, not exchange VWAP.
    Volume rule is arbitrary initial fixture threshold, not calibrated.
    All outputs remain WAIT, with no live execution contract.
    """
    return patterns_snapshot(build_snapshot(payload,now))

def patterns_snapshot(snap):
    """Reuse the same already-validated synthetic snapshot across paths."""
    base=evaluate(snap)
    m=snap.get(1)
    hits={side:list(names) for side,names in base["hypotheses"]}
    def add(side,name):
        hits.setdefault(side,[]).append(name)
    if len(m)>=7:
        latest,prev=m[-1],m[-2]
        prior=m[-6:-1]
        avg=sum(b.volume for b in prior)/len(prior)
        hi=max(b.high for b in prior);lo=min(b.low for b in prior)
        if hi>lo and avg>0 and latest.volume>=2*avg:
            if prev.close<=hi<latest.close:add("LONG","relative_volume_breakout")
            if prev.close>=lo>latest.close:add("SHORT","relative_volume_breakout")
        # Freeze reference at previous closed bar; require touch and close
        # away in the same closed bar; previous close already on trend side.
        history=m[:-1]
        total=sum(b.volume for b in history)
        if total>0:
            v=sum((b.high+b.low+b.close)/3*b.volume for b in history)/total
            if prev.close>v and latest.low<=v<latest.close and latest.close>latest.open:
                add("LONG","bar_vwap_pullback")
            if prev.close<v and latest.high>=v>latest.close and latest.close<latest.open:
                add("SHORT","bar_vwap_pullback")
    return {**base,"hypotheses":tuple((side,tuple(hits[side])) for side in ("LONG","SHORT") if side in hits),
            "push_allowed":False,"trade_action_enabled":False,"place_order":False}

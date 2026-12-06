"""Parallel research signals with per-path context, never live admission.
No raw retention, push, order, risk bypass or provider requests.
"""
from v109.independent_m1_research import build_snapshot
from v109.coverage_strategy_study import patterns_snapshot
from v109.smc_ob_study import NAME,hypothesis
from v109.extended_patterns import EXTRA_PATHS,extra_available,validate_rules
from v109.final_patterns import FINAL_PATHS,final_available,validate_final,sector_snapshots
from v109.shared_replay import PATHS

ALL_PATHS=PATHS+EXTRA_PATHS+FINAL_PATHS

def parallel(payload,now,*,daily=None,benchmark=None,extra_rules=None,
             sector_payloads=None,target_sector=None,final_rules=None):
    """A bad optional reference affects its own path only. A bad common
    stock snapshot fails the entire evaluation. Missing/invalid context
    is not a negative signal and is separately reported.
    """
    snap=build_snapshot(payload,now)
    base=patterns_snapshot(snap)
    hits={s:list(n) for s,n in base["hypotheses"]}
    unavailable={}
    def add(pairs):
        for side,name in pairs:hits.setdefault(side,[]).append(name)
    def reject(names,reason):
        for name in names:unavailable[name]=reason
    try:
        if daily is None:reject((NAME,),"missing_daily")
        else:
            event=hypothesis(snap,daily)
            if event:add(((event["side"],NAME),))
    except (ValueError,TypeError,KeyError,AttributeError,OverflowError):
        reject((NAME,),"invalid_daily")
    if extra_rules is None:
        reject(EXTRA_PATHS,"missing_rules")
    else:
        validate_rules(extra_rules)
        bp=None
        if benchmark is None:reject((EXTRA_PATHS[0],),"missing_benchmark")
        else:
            try:
                bp=build_snapshot(benchmark,now)
                if bp.closed_at!=snap.closed_at or tuple(b.start for b in bp.get(1))!=tuple(b.start for b in snap.get(1)):
                    raise ValueError("unaligned")
            except (ValueError,TypeError,KeyError,AttributeError,OverflowError):
                bp=None;reject((EXTRA_PATHS[0],),"invalid_benchmark")
        add(extra_available(snap,bp,extra_rules))
    if final_rules is None:
        reject(FINAL_PATHS,"missing_rules")
    else:
        validate_final(final_rules)
        ss=None
        if sector_payloads is None or target_sector is None:reject((FINAL_PATHS[1],),"missing_sector")
        else:
            try:
                ss=sector_snapshots(sector_payloads,now)
                times=tuple(b.start for b in snap.get(1))
                if target_sector not in ss or any(s.closed_at!=snap.closed_at or tuple(b.start for b in s.get(1))!=times for s in ss.values()):
                    raise ValueError("unaligned")
            except (ValueError,TypeError,KeyError,AttributeError,OverflowError):
                ss=None;reject((FINAL_PATHS[1],),"invalid_sector")
        add(final_available(snap,ss,target_sector,final_rules))
    groups=tuple((s,tuple(dict.fromkeys(hits[s]))) for s in ("LONG","SHORT") if s in hits)
    return {"sample":True,"direction":"WAIT","hypotheses":groups,
            "candidate_present":bool(groups),"direction_conflict":len(groups)>1,
            "unavailable_context":unavailable,"closed_at":snap.closed_at.isoformat(),
            "push_allowed":False,"trade_action_enabled":False,"place_order":False}

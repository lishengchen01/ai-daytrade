"""Synthetic missed-opportunity audit. No live admission, order or push."""
from collections import Counter
from v109.independent_m1_research import build_snapshot
from v109.parallel_candidates import parallel
from v109.shared_replay import validate,_simulate

# Only optional contextual gates can be removed in comparisons. Neither
# strategy-specific pattern logic nor common safety is relaxed.
AUX=("market_alignment","sector_alignment","news_alignment","regime_alignment")
SAFETY=("fresh_data","eligible","authorized","risk_available")
HORIZONS=(5,15,30)
DELAYS=(1,3,5)

def _observations(bars,i,side,a,h,delay=0):
    j=i+delay
    if j+h>len(bars):return None
    window=bars[j:j+h];entry=window[0].open;exit=window[-1].close
    d=1 if side=="LONG" else -1
    favorable=max(b.high for b in window) if d==1 else min(b.low for b in window)
    adverse=min(b.low for b in window) if d==1 else max(b.high for b in window)
    return (d*(exit-entry)/entry-(a.entry_bps+a.exit_bps*exit/entry)/10000,
            max(0,d*(favorable-entry)/entry),max(0,-d*(adverse-entry)/entry))

def _stats(rows):
    n=len(rows)
    return {"observations":n,
            "mean_net_fixed_horizon_return":sum(x[0] for x in rows)/n if n else None,
            "positive_after_cost_fraction":sum(x[0]>0 for x in rows)/n if n else None,
            "mean_mfe":sum(x[1] for x in rows)/n if n else None,
            "mean_mae":sum(x[2] for x in rows)/n if n else None}

def audit(payload,end,a,*,evidence,context=None):
    """Evidence maps (minute index, side) to caller-supplied synthetic
    safety/aux flags (True/False/None). Not historical proof of gate state.
    No data from future bars used in signal generation. Unavailable
    evidence is unknown; safety fails closed. Compare only safety-cleared,
    nonconflicting candidates. Repeated events may have overlapping
    forward windows and are not independent trades.
    """
    validate(a)
    if not isinstance(evidence,dict):raise ValueError("fixture evidence required")
    if context is None:context={}
    if not isinstance(context,dict):raise ValueError("context mapping required")
    bars=build_snapshot(payload,end).get(1)
    groups={};unknown=Counter();blocked=Counter()
    strict={};baseline={};omit={k:{} for k in AUX}
    rejected=[];accepted=[];safety_blocked=conflicts=0
    for i in range(1,len(bars)+1):
        cutoff=bars[i-1].start
        from datetime import timedelta
        cutoff+=timedelta(minutes=1)
        out=parallel(payload,cutoff,**context)
        unknown.update(out["unavailable_context"].keys())
        g=out["hypotheses"]
        if not g:continue
        groups[i]=g
        if len(g)>1:
            conflicts+=1
            continue
        side,names=g[0]
        row=evidence.get((i,side),{})
        if not isinstance(row,dict) or set(row)-set(AUX+SAFETY) or any(v is not True and v is not False and v is not None for v in row.values()):
            raise ValueError("invalid fixture gate evidence")
        failed_safety=[k for k in SAFETY if row.get(k) is not True]
        if failed_safety:
            safety_blocked+=1;blocked.update("safety:"+k for k in failed_safety)
            continue
        failed=[k for k in AUX if row.get(k) is not True]
        blocked.update("aux:"+k for k in failed)
        baseline[i]=g
        if failed:rejected.append((i,side))
        else:strict[i]=g;accepted.append((i,side))
        for k in AUX:
            if not any(x!=k for x in failed):omit[k][i]=g
    outcomes={}
    for label,events in (("aux_rejected",rejected),("aux_passed",accepted)):
        outcomes[label]={}
        for h in HORIZONS:
            rows=[r for i,s in events if (r:=_observations(bars,i,s,a,h)) is not None]
            outcomes[label][h]={**_stats(rows),"insufficient_future":len(events)-len(rows)}
    delays={}
    for h in HORIZONS:
        delays[h]={}
        for delay in DELAYS:
            paired=[]
            for i,g in baseline.items():
                s=g[0][0]
                immediate=_observations(bars,i,s,a,h)
                late=_observations(bars,i,s,a,h,delay)
                if immediate is not None and late is not None:
                    d=1 if s=="LONG" else -1
                    entry_change=d*(bars[i+delay].open/bars[i].open-1)
                    paired.append((immediate[0],late[0],entry_change))
            n=len(paired)
            delays[h][delay]={"paired":n,"excluded":len(baseline)-n,
                "mean_late_minus_immediate_net":sum(y-x for x,y,z in paired)/n if n else None,
                "mean_adverse_entry_change":sum(z for x,y,z in paired)/n if n else None}
    strict_result=_simulate(bars,strict,a,"combined")
    variants={}
    for k,events in omit.items():
        r=_simulate(bars,events,a,"combined")
        variants[k]={"additional_candidates":len(events)-len(strict),
                     "net_delta_vs_strict":r["net"]-strict_result["net"],"metrics":r}
    return {"sample":True,"direction":"WAIT","push_allowed":False,"place_order":False,
            "candidate_minutes":len(groups),"conflict_minutes":conflicts,
            "safety_blocked_minutes":safety_blocked,"aux_rejected_minutes":len(rejected),
            "aux_passed_minutes":len(accepted),"context_unavailable_evaluations":dict(unknown),
            "block_counts":dict(blocked),"fixed_horizon_outcomes":outcomes,
            "delay_comparison":delays,"strict_aux":strict_result,
            "parallel_without_aux":_simulate(bars,baseline,a,"combined"),
            "single_aux_removal":variants,"real_performance_verified":False}

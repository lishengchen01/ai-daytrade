"""R02 independent offline research. Fixed hypotheses; no production imports.
All returns are one-share simulations normalized by the SAME original signal
risk reference. Never outputs orders or authorizes deployment.
"""
from __future__ import annotations
from collections import defaultdict
from dataclasses import dataclass
from statistics import mean, median
from datetime import datetime
from v109.attack_defense_replay import (
    Rules, TW, finite, validate_rules, validate_session, _cost, _admit,
    _paired_lower, read_local
)
import argparse
import json

MODES=("fixed_1r","fixed_chase","floor_1r","floor_1p5r",
       "delay_control","delay_volume","delay_false_break_veto")
DELAYED=frozenset(MODES[-3:])

@dataclass(frozen=True)
class Fill:
    at: datetime
    net: float
    common_r: float
    reason: str
    side: int


def _atr(prefix,n):
    return mean(max(b.high-b.low,abs(b.high-a.close),abs(b.low-a.close))
                for a,b in zip(prefix[-n-1:-1],prefix[-n:]))


def _plan(prefix,original,r,d,mode,stress):
    """Only previously closed bars. Stop cap cannot expand to fit costs."""
    anchor=prefix[-1].close
    cap=original*r.stop_fraction
    if not 0<anchor<=100 or not 0<cap<anchor:return None
    if mode in MODES[:2]:
        risk=cap;target_r=1.
    else:
        v=_atr(prefix,r.lookback)
        if not v>0:return None
        maxrisk=min(cap,r.atr_cap*v)
        window=prefix[-r.lookback:]
        structural=anchor-min(b.low for b in window) if d==1 else max(b.high for b in window)-anchor
        target_r=1. if mode=="floor_1r" else 1.5
        # Freeze at least one ATR, but structural/ATR/reference caps hard.
        # Cost feasibility checked at observed reference, no next-bar info.
        risk=max(v,min(structural,maxrisk))
        if not 0<risk<=maxrisk or maxrisk>=anchor:return None
        def passes(x):
            return _admit(anchor,anchor-d*x,anchor+d*target_r*x,d,r,stress,True)
        if not passes(maxrisk):return None
        if not passes(risk):
            lo,hi=risk,maxrisk
            for _ in range(48):
                mid=(lo+hi)/2
                if passes(mid):hi=mid
                else:lo=mid
            risk=hi
    stop=anchor-d*risk;target=anchor+d*target_r*risk
    if stop<=0 or target<=0:return None
    return anchor,stop,target,risk


def _confirm(bars,origin,d,r,mode):
    # Signal at start of origin minute. The origin bar itself completes one
    # minute later; use it only for the delayed policy. No hidden final high.
    if mode not in DELAYED:return True
    orig=bars[origin-1];follow=bars[origin]
    if mode=="delay_volume":
        typical=median(b.volume for b in bars[origin-r.lookback:origin])
        return d*(follow.close-orig.close)>0 and follow.volume>=1.15*typical
    if mode=="delay_false_break_veto":
        before=bars[origin-r.lookback-1:origin-1]
        edge=max(b.high for b in before) if d==1 else min(b.low for b in before)
        return not (d*(orig.close-edge)>0 and d*(follow.close-edge)<=0)
    return True


def simulate(s,r,mode,*,stress=1):
    validate_rules(r);validate_session(s)
    if mode not in MODES or not finite(stress) or not 1<=stress<=5:
        raise ValueError("unsupported mode or cost stress")
    by_at={b.at:i for i,b in enumerate(s.bars)}
    events=defaultdict(set)
    skips=defaultdict(int)
    for e in s.signals:
        origin=by_at[e.at]
        i=origin+int(mode in DELAYED)
        if i>=len(s.bars):skips["no_next_bar"]+=1
        else:events[i].add((origin,e.side))
    trades=[];position=None
    for i,b in enumerate(s.bars):
        es=events.get(i,set())
        if es:
            if position is not None:skips["occupied"]+=len(es)
            elif len(es)!=1:skips["conflict"]+=len(es)
            else:
                origin,side=next(iter(es));d=1 if side=="LONG" else -1
                if origin<r.lookback+1:skips["warmup"]+=1
                else:
                    original=s.bars[origin-1].close
                    common=original*r.stop_fraction
                    if original>100:skips["price"]+=1
                    elif not _confirm(s.bars,origin,d,r,mode):skips["confirmation"]+=1
                    else:
                        plan=_plan(s.bars[:i],original,r,d,mode,stress)
                        if plan is None:skips["cost_or_atr_cap"]+=1
                        else:
                            _,stop,target,_=plan
                            if not _admit(b.open,stop,target,d,r,stress,mode!="fixed_1r"):
                                skips["fill_or_chase"]+=1
                            else:
                                # At adverse delayed fill, do not allow risk
                                # distance beyond original absolute cap.
                                if d*(b.open-stop)>common+1e-10 and mode!="fixed_1r":
                                    skips["entry_risk_cap"]+=1
                                else:position=(i,d,b.open,stop,target,common)
        if position is None:continue
        start,d,entry,stop,target,common=position
        if b.low<=stop if d==1 else b.high>=stop:
            fill=min(stop,b.open) if d==1 else max(stop,b.open);reason="stop"
        elif b.high>=target if d==1 else b.low<=target:
            fill=target;reason="target"
        elif i-start+1>=r.max_hold or i==len(s.bars)-1:
            fill=b.close;reason="time"
        else:continue
        net=d*(fill-entry)-_cost(entry,fill,r,stress)
        trades.append(Fill(b.at,net,net/common,reason,d));position=None
    if len(trades)+sum(skips.values())!=len(s.signals):
        raise AssertionError("unaccounted signals")
    return trades,dict(skips)


def evaluate(sessions,r,dates,mode,*,stress=1,regimes=None):
    dates=set(dates)
    daily={d:0. for d in dates};counts=defaultdict(int);by_time=defaultdict(float)
    trades=[];signals=0
    for s in sessions:
        d=s.bars[0].at.astimezone(TW).date()
        if d not in dates:continue
        signals+=len(s.signals)
        ts,skip=simulate(s,r,mode,stress=stress)
        for k,v in skip.items():counts[k]+=v
        for f in ts:
            daily[d]+=f.common_r;by_time[f.at]+=f.common_r
        trades.extend(ts)
    eq=peak=dd=0.
    for k in sorted(by_time):
        eq+=by_time[k];peak=max(eq,peak);dd=max(dd,peak-eq)
    total=sum(daily.values());n=len(trades)
    metrics={"signals":signals,"trades":n,"win_rate":sum(f.net>0 for f in trades)/n if n else None,
             "common_r":total,"common_r_per_signal":total/signals if signals else None,
             "common_r_per_trade":total/n if n else None,"drawdown_r":dd,
             "long":sum(f.side==1 for f in trades),"short":sum(f.side==-1 for f in trades),
             "skips":dict(counts)}
    if regimes is not None:
        buckets=defaultdict(list)
        for d in sorted(dates):buckets[regimes[d]].append(daily[d])
        metrics["scenario_r"]={k:{"days":len(v),"common_r":sum(v)} for k,v in sorted(buckets.items())}
    return metrics,daily


def _compare(sessions,r,dates,candidate,regimes):
    base,bd=evaluate(sessions,r,dates,MODES[0],regimes=regimes)
    cand,cd=evaluate(sessions,r,dates,candidate,regimes=regimes)
    sb,_=evaluate(sessions,r,dates,MODES[0],stress=2,regimes=regimes)
    sc,_=evaluate(sessions,r,dates,candidate,stress=2,regimes=regimes)
    lower=_paired_lower([cd[d]-bd[d] for d in sorted(dates)])
    checks={"min_days":len(dates)>=20,"min_trades":min(base["trades"],cand["trades"])>=100,
            "positive":cand["common_r"]>0,
            "paired_lower_positive":lower is not None and lower>0,
            "drawdown_not_worse":cand["drawdown_r"]<=base["drawdown_r"],
            "stress":sc["trades"]>=100 and sc["common_r"]>max(0,sb["common_r"])
                     and sc["drawdown_r"]<=sb["drawdown_r"]}
    if regimes is not None:
        checks["scenario_not_worse"]=len(cand["scenario_r"])>=3 and all(
            x["common_r"]>=base["scenario_r"][k]["common_r"]
            for k,x in cand["scenario_r"].items())
    matched=evaluate(sessions,r,dates,"delay_control",regimes=regimes)[0] if candidate in DELAYED else None
    return {"control":base,"candidate":cand,"stress_control":sb,"stress_candidate":sc,
            "matched_delay_control":matched,
            "paired_daily_delta_lower_95_r":lower,"checks":checks,"screen_passed":all(checks.values())}


def cycle(sessions,r,*,holdout,final_days,source,regimes=None):
    validate_rules(r)
    if source not in ("synthetic_fixture","authorized_local_unverified") or not sessions:
        raise ValueError("classified data required")
    days=sorted({validate_session(s) for s in sessions})
    if source!="synthetic_fixture" and days[-1]>=datetime.now(TW).date():
        raise ValueError("past sessions only")
    if (type(holdout) is not int or type(final_days) is not int or
        min(holdout,final_days)<1 or holdout+final_days>=len(days)):
        raise ValueError("three disjoint sets required")
    if regimes is not None and (source!="synthetic_fixture" or set(regimes)!=set(days)):
        raise ValueError("fixture labels only")
    train=days[:-holdout-final_days];test=days[-holdout-final_days:-final_days];final=days[-final_days:]
    exploration={mode:evaluate(sessions,r,train,mode,regimes=regimes)[0] for mode in MODES}
    candidates=[m for m in MODES[1:] if exploration[m]["trades"]>=30]
    # Selection occurs only on discovery data. No retuning from either suffix.
    frozen=max(candidates,key=lambda m:(exploration[m]["common_r"],-MODES.index(m))) if candidates else None
    out={"status":"FIXTURE_ONLY" if source=="synthetic_fixture" else "NO_PROMOTION",
         "source":source,"split_days":[len(train),len(test),len(final)],"sessions":len(sessions),
         "exploration":exploration,"frozen_candidate":frozen,"deploy_allowed":False,
         "push_allowed":False,"place_order":False,"control_is_production":False,
         "normalized_to_original_reference_risk":True,"portfolio_modeled":False,
         "abstain_reference_r":0.0}
    if frozen:
        out["holdout"]=_compare(sessions,r,test,frozen,regimes)
        out["final"]=_compare(sessions,r,final,frozen,regimes)
        ok=(len(train)>=20 and exploration[frozen]["common_r"]>max(0.,exploration[MODES[0]]["common_r"])
            and out["holdout"]["screen_passed"] and out["final"]["screen_passed"])
        out["discovery_positive"]=exploration[frozen]["common_r"]>0
        out["numeric_screen_passed"]=ok
        if ok and source!="synthetic_fixture":out["status"]="EVIDENCE_REVIEW_REQUIRED"
    else:out["numeric_screen_passed"]=False
    return out


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--bars",required=True);p.add_argument("--signals",required=True)
    p.add_argument("--confirm-authorized-point-in-time",action="store_true")
    for k in ("stop-fraction","atr-cap","min-net-rr","entry-bps","exit-bps"):
        p.add_argument("--"+k,type=float,required=True)
    for k in ("lookback","max-hold","holdout","final-days"):
        p.add_argument("--"+k,type=int,required=True)
    a=p.parse_args()
    try:
        if not a.confirm_authorized_point_in_time:raise ValueError("authority required")
        r=Rules(a.stop_fraction,a.atr_cap,a.lookback,a.min_net_rr,a.max_hold,a.entry_bps,a.exit_bps)
        out=cycle(read_local(a.bars,a.signals),r,holdout=a.holdout,final_days=a.final_days,
                  source="authorized_local_unverified")
        print(json.dumps(out,allow_nan=False))
    except (OSError,ValueError,TypeError,OverflowError,AttributeError,KeyError):
        print(json.dumps({"status":"BLOCKED_DATA_OR_ASSUMPTIONS","deploy_allowed":False,
                          "push_allowed":False,"place_order":False}))
        return 2
    return 0
if __name__=="__main__":raise SystemExit(main())

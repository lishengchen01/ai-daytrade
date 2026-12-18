"""Offline, research-only comparison of exit policies on frozen signal events.

No market APIs, installed scanner imports, private credentials, push or orders.
CSV input is caller-authorized point-in-time data; never writes market rows.
All profits are independent one-share simulations, NOT portfolio performance.
"""
from __future__ import annotations
import argparse
import csv
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, time, timedelta
import json
import math
from pathlib import Path
import random
from statistics import mean
from zoneinfo import ZoneInfo

TW = ZoneInfo("Asia/Taipei")
POLICIES = ("fixed_1r", "fixed_1r_cost_chase", "structure_atr_1r",
            "structure_atr_cost_chase", "structure_atr_trail")
BASELINE = POLICIES[0]  # research control, NOT a V1.09.1 performance replay
START = time(9)
END = time(13,20)
N_BARS = 260


@dataclass(frozen=True)
class Bar:
    at: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float


@dataclass(frozen=True)
class Signal:
    at: datetime  # first instant AFTER the signal bar completes
    side: str


@dataclass(frozen=True)
class Session:
    bars: tuple[Bar, ...]
    signals: tuple[Signal, ...]


@dataclass(frozen=True)
class Rules:
    stop_fraction: float
    atr_cap: float
    lookback: int
    min_net_rr: float
    max_hold: int
    entry_bps: float
    exit_bps: float


def finite(x):
    return isinstance(x,(float,int)) and not isinstance(x,bool) and math.isfinite(x)


def validate_rules(r):
    if not isinstance(r,Rules) or not all(finite(x) for x in
       (r.stop_fraction,r.atr_cap,r.min_net_rr,r.entry_bps,r.exit_bps)):
        raise ValueError("invalid research assumptions")
    if not (0<r.stop_fraction<.2 and 0<r.atr_cap<=10 and
            0<r.min_net_rr<=1 and type(r.lookback) is int and 3<=r.lookback<=60
            and type(r.max_hold) is int and 1<=r.max_hold<=N_BARS
            and 0<=r.entry_bps<500 and 0<=r.exit_bps<500):
        raise ValueError("invalid research assumptions")


def _timestamp(value):
    t = datetime.fromisoformat(value)
    if t.utcoffset() is None: raise ValueError("timezone required")
    t = t.astimezone(TW)
    if t.second or t.microsecond: raise ValueError("minute timestamp required")
    return t


def validate_session(s):
    if not isinstance(s,Session) or len(s.bars)!=N_BARS:
        raise ValueError("complete 09:00–13:19 session required")
    day=s.bars[0].at.astimezone(TW).date()
    if day.weekday()>=5: raise ValueError("weekday session required")
    start=datetime.combine(day,START,TW)
    for i,b in enumerate(s.bars):
        if (b.at.utcoffset() is None or b.at!=start+timedelta(minutes=i)
            or not all(finite(x) for x in (b.open,b.high,b.low,b.close,b.volume))
            or not 0<b.low<=min(b.open,b.close)<=max(b.open,b.close)<=b.high
            or b.volume<=0):
            raise ValueError("invalid or missing completed regular-session bar")
    seen=set()
    for e in s.signals:
        if (e.at.utcoffset() is None or e.at not in {b.at for b in s.bars[1:]}
            or e.side not in ("LONG","SHORT") or (e.at,e.side) in seen):
            raise ValueError("invalid or duplicate point-in-time event")
        seen.add((e.at,e.side))
    return day


def _price_plan(bars, r, d, policy):
    # Only prefix ending BEFORE the next entry bar. All plans reference same
    # observed close, never subsequent highs/lows. Structural cap as separate
    # testable hypothesis; it is NOT a verified best stop or executable quote.
    ref=bars[-1].close
    risk=ref*r.stop_fraction
    if policy.startswith("structure"):
        w=bars[-r.lookback:]
        tr=[max(b.high-b.low,abs(b.high-a.close),abs(b.low-a.close))
            for a,b in zip(bars[-r.lookback-1:-1],w)]
        atr=mean(tr)
        structure=(ref-min(b.low for b in w)) if d==1 else (max(b.high for b in w)-ref)
        risk=min(structure,r.atr_cap*atr)
    if risk<=0 or risk>=ref: return None
    return ref,ref-d*risk,ref+d*risk,risk


def _cost(entry, exit_, r, cost_multiplier):
    return cost_multiplier*(entry*r.entry_bps+exit_*r.exit_bps)/10000


def _admit(entry, stop, target, d, r, cost_multiplier, chase):
    if not 0<entry<=100 or d*(entry-stop)<=0 or d*(target-entry)<=0:
        return False
    if not chase: return True
    risk=d*(entry-stop)+_cost(entry,stop,r,cost_multiplier)
    reward=d*(target-entry)-_cost(entry,target,r,cost_multiplier)
    return reward>=r.min_net_rr*risk


def simulate(s,r,policy,*,cost_multiplier=1):
    validate_rules(r);validate_session(s)
    if policy not in POLICIES or not finite(cost_multiplier) or not 1<=cost_multiplier<=5:
        raise ValueError("invalid simulation")
    events=defaultdict(set)
    for e in s.signals: events[e.at].add(e.side)
    trades=[];skips=defaultdict(int);position=None
    for i,b in enumerate(s.bars):
        sides=events.get(b.at,set())
        if sides:
            if position is not None: skips["occupied"]+=1
            elif len(sides)!=1: skips["conflict"]+=1
            elif i<r.lookback+1: skips["warmup"]+=1
            else:
                d=1 if next(iter(sides))=="LONG" else -1
                pp=_price_plan(s.bars[:i],r,d,policy)
                if pp is None: skips["invalid_plan"]+=1
                else:
                    ref,stop,target,planned_r=pp
                    if ref>100 or not _admit(b.open,stop,target,d,r,cost_multiplier,
                           "chase" in policy or policy.endswith("trail")):
                        skips["price_or_chase"]+=1
                    else:
                        # Normalize by the actual assumed entry's initial
                        # risk including modeled entry/exit costs.
                        initial_r=d*(b.open-stop)+_cost(b.open,stop,r,cost_multiplier)
                        position=(i,d,b.open,stop,target,initial_r,planned_r)
        if position is None: continue
        start,d,entry,stop,target,initial_r,planned_r=position
        hit_stop=b.low<=stop if d==1 else b.high>=stop
        hit_target=b.high>=target if d==1 else b.low<=target
        if hit_stop: # conservative ambiguous bar; adverse gap honored
            fill=min(stop,b.open) if d==1 else max(stop,b.open);reason="stop"
        elif hit_target: fill=target;reason="target"
        elif i-start+1>=r.max_hold or i==len(s.bars)-1:
            fill=b.close;reason="time"
        else:
            # Tighten only at close of this bar; cannot hit changed stop
            # retrospectively. Target unchanged; never widen the stop.
            if policy.endswith("trail") and d*(b.close-entry)>=.5*planned_r:
                new_stop=b.close-d*.5*planned_r
                stop=max(stop,new_stop) if d==1 else min(stop,new_stop)
                position=(start,d,entry,stop,target,initial_r,planned_r)
            continue
        gross=d*(fill-entry)
        cost=_cost(entry,fill,r,cost_multiplier)
        trades.append((b.at,gross-cost,(gross-cost)/initial_r,reason,d,cost))
        position=None
    return trades,dict(skips)


def _metrics(trades, dates):
    # Equal exit-time trades aggregated before drawdown calculation; no
    # assumed order across symbols and no shared-capital/portfolio claim.
    by_time=defaultdict(float)
    daily={d:0. for d in dates}
    for t,net,rr,reason,d,cost in trades:
        by_time[t]+=rr;daily[t.astimezone(TW).date()]+=rr
    equity=peak=dd=0.
    for t in sorted(by_time):
        equity+=by_time[t];peak=max(peak,equity);dd=max(dd,peak-equity)
    count=len(trades)
    return {"trades":count,"win_rate":sum(x[1]>0 for x in trades)/count if count else None,
            "net_r":sum(x[2] for x in trades),"expectancy_r":mean(x[2] for x in trades) if count else None,
            "modeled_cost_per_share_sum":sum(x[5] for x in trades),
            "realized_drawdown_r":dd,
            "long_trades":sum(x[4]==1 for x in trades),"short_trades":sum(x[4]==-1 for x in trades)},daily


def _evaluate(sessions,r,dates,policy,cost=1):
    all_trades=[];skips=defaultdict(int)
    for s in sessions:
        if s.bars[0].at.astimezone(TW).date() not in dates: continue
        t,k=simulate(s,r,policy,cost_multiplier=cost);all_trades.extend(t)
        for key,v in k.items():skips[key]+=v
    metrics,daily=_metrics(all_trades,dates)
    return {**metrics,"skips":dict(skips)},daily


def _paired_lower(delta):
    # Circular 5-trading-day block bootstrap; deterministic. One frozen
    # candidate tested on final holdout, not a search over holdout outcomes.
    if len(delta)<20:return None
    rng=random.Random(20261219);n=len(delta);values=[]
    for _ in range(2000):
        values.append(mean([delta[(i+j)%n] for i in
                            [rng.randrange(n) for _ in range((n+4)//5)]
                            for j in range(5)][:n]))
    return sorted(values)[99]  # conservative lower 5th percentile


def research_cycle(sessions,r,*,source,holdout_days):
    validate_rules(r)
    if source not in ("synthetic_fixture","authorized_local_unverified"):
        raise ValueError("explicit source classification required")
    if not sessions:raise ValueError("no sessions")
    dates=sorted({validate_session(s) for s in sessions})
    if type(holdout_days) is not int or not 1<=holdout_days<len(dates):
        raise ValueError("disjoint discovery/holdout days required")
    train=set(dates[:-holdout_days]);test=set(dates[-holdout_days:])
    # Freeze candidate using discovery only. Minimum sample is a
    # conservative pre-registered research gate, not a proof of efficacy.
    discovery={p:_evaluate(sessions,r,train,p)[0] for p in POLICIES}
    choices=[p for p in POLICIES[1:] if discovery[p]["trades"]>=30]
    winner=max(choices,key=lambda p:(discovery[p]["net_r"],-POLICIES.index(p))) if choices else None
    base,bd=_evaluate(sessions,r,test,BASELINE)
    result={"source":source,"status":"NO_PROMOTION","policies":list(POLICIES),
            "discovery_days":len(train),"holdout_days":len(test),"symbol_sessions":len(sessions),
            "discovery":discovery,"frozen_candidate":winner,"holdout_control":base,
            "control_is_production":False,"push_allowed":False,"place_order":False,
            "deploy_allowed":False,"portfolio_modeled":False}
    if winner:
        c,cd=_evaluate(sessions,r,test,winner)
        cb,cbd=_evaluate(sessions,r,test,BASELINE,2)
        cc,ccd=_evaluate(sessions,r,test,winner,2)
        lower=_paired_lower([cd[d]-bd[d] for d in sorted(test)])
        passed=(len(train)>=20 and len(test)>=20 and min(base["trades"], c["trades"])>=100
                and discovery[winner]["net_r"]>discovery[BASELINE]["net_r"]
                and c["expectancy_r"] is not None and c["expectancy_r"]>0
                and lower is not None and lower>0 and cc["net_r"]>cb["net_r"]
                and cc["net_r"]>0 and c["realized_drawdown_r"]<=base["realized_drawdown_r"]
                and cc["realized_drawdown_r"]<=cb["realized_drawdown_r"])
        result.update({"holdout_candidate":c,"stress_control":cb,"stress_candidate":cc,
                       "paired_daily_mean_delta_lower_95_r":lower,"numeric_screen_passed":passed})
        if source=="authorized_local_unverified" and passed:
            result["status"]="EVIDENCE_REVIEW_REQUIRED"  # never deploy
    if source=="synthetic_fixture":result["status"]="FIXTURE_ONLY"
    return result


def read_local(bars_path,signals_path):
    # The data owner attests lawful source and point-in-time instrument/side
    # eligibility. Actual source rights, completeness of universe and signal
    # provenance remain independent review requirements. No raw row output.
    grouped=defaultdict(list);events=defaultdict(list)
    with Path(bars_path).open(encoding="utf-8-sig",newline="") as f:
        rows=csv.DictReader(f)
        if set(rows.fieldnames or ())!={"symbol","start","open","high","low","close","volume"}:
            raise ValueError("unsupported bars schema")
        for x in rows:
            at=_timestamp(x["start"])
            if not x["symbol"].strip():raise ValueError("empty symbol")
            grouped[x["symbol"],at.date()].append(Bar(at,*(float(x[k]) for k in
                                                         ("open","high","low","close","volume"))))
    with Path(signals_path).open(encoding="utf-8-sig",newline="") as f:
        rows=csv.DictReader(f)
        if set(rows.fieldnames or ())!={"symbol","signal_at","side"}:
            raise ValueError("unsupported event schema")
        for x in rows:
            at=_timestamp(x["signal_at"]);key=x["symbol"],at.date()
            if key not in grouped:raise ValueError("event without session")
            events[key].append(Signal(at,x["side"]))
    sessions=[Session(tuple(sorted(b,key=lambda x:x.at)),tuple(events[key]))
              for key,b in sorted(grouped.items())]
    for s in sessions:validate_session(s)
    return sessions


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--bars",required=True);p.add_argument("--signals",required=True)
    p.add_argument("--confirm-authorized-point-in-time",action="store_true")
    for k in ("stop-fraction","atr-cap","min-net-rr","entry-bps","exit-bps"):
        p.add_argument("--"+k,type=float,required=True)
    for k in ("lookback","max-hold","holdout-days"):p.add_argument("--"+k,type=int,required=True)
    a=p.parse_args()
    try:
        if not a.confirm_authorized_point_in_time:raise ValueError("authorization missing")
        r=Rules(a.stop_fraction,a.atr_cap,a.lookback,a.min_net_rr,a.max_hold,a.entry_bps,a.exit_bps)
        out=research_cycle(read_local(a.bars,a.signals),r,source="authorized_local_unverified",
                           holdout_days=a.holdout_days)
    except (OSError,ValueError,TypeError,OverflowError,AttributeError,KeyError):
        print(json.dumps({"status":"BLOCKED_DATA_OR_ASSUMPTIONS","deploy_allowed":False,
                          "push_allowed":False,"place_order":False}))
        return 2
    print(json.dumps(out,allow_nan=False))
    return 0


if __name__=="__main__":raise SystemExit(main())

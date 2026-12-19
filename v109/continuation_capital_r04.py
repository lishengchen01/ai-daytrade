"""R04 research-only breakout continuation and capital-constrained replay.
No production scanner, credentials, network, orders or notifications.
All executions are minute-bar assumptions, never broker fills.
"""
from __future__ import annotations
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime
from math import floor
from statistics import median
import argparse
import json

from v109.attack_defense_replay import (
    Rules, TW, finite, validate_rules, validate_session, _paired_lower,
)
from v109.point_in_time_regime import load_local

# Frozen factorial contrasts, not an adaptive search of validation outcomes.
MODES = ("immediate_fixed", "delay_fixed", "confirm_fixed",
         "confirm_structure", "confirm_trail", "confirm_scale")
CONTROL = MODES[0]
CANDIDATE = "confirm_trail"
SLOTS = tuple(range(25, 240, 10))
DELAY = 2
LOT = 1000  # board-lot only; no odd-lot assumption
TARGET_R = 2.0

@dataclass(frozen=True)
class Capital:
    initial: float
    gross_cap: float
    trade_risk: float
    positions: int

def validate_capital(c):
    if not isinstance(c, Capital) or not all(finite(x) for x in
            (c.initial, c.gross_cap, c.trade_risk)):
        raise ValueError("explicit capital assumptions required")
    if not (0 < c.trade_risk <= c.initial and 0 < c.gross_cap <= c.initial
            and type(c.positions) is int and 1 <= c.positions <= 100):
        raise ValueError("invalid capital assumptions")

@dataclass(frozen=True)
class Trigger:
    i: int
    side: int
    edge: float
    ref: float

@dataclass(frozen=True)
class Plan:
    stop: float
    target: float
    first: float
    common: float
    risk: float

@dataclass
class Position:
    i: int
    side: int
    entry: float
    stop: float
    target: float
    first: float
    common: float
    risk: float
    initial_qty: int
    qty: int
    net: float = 0.
    scaled: bool = False


def trigger(prefix, i):
    """A crossing of a completed 20-bar range, not a future swing point."""
    if len(prefix)!=i:
        raise ValueError("trigger cutoff mismatch")
    if len(prefix) < 21:
        return None
    prior = prefix[-21:-1]
    edge_hi=max(b.high for b in prior)
    edge_lo=min(b.low for b in prior)
    c=prefix[-1].close
    if not 0 < c <= 100:
        return None
    if c > edge_hi:
        return Trigger(i, 1, edge_hi, c)
    if c < edge_lo:
        return Trigger(i, -1, edge_lo, c)
    return None


def confirmation(prefix, t):
    """Two completed bars after trigger: both hold original broken edge.
    Separate explicit false-break label from no directional follow-through.
    Never labels a future bar at the initial trigger time.
    """
    if len(prefix) != t.i + DELAY:
        raise ValueError("confirmation requires exact data cutoff")
    a,b=prefix[t.i:t.i+DELAY]
    d=t.side
    if min(d*(a.close-t.edge),d*(b.close-t.edge)) <= 0:
        return "false_break"
    if d*(b.close-t.ref) <= 0:
        return "no_continuation"
    # Volume is diagnostic, not an additional mandatory production gate.
    return "continuation"


def fee(entry, exit_, r, stress):
    return stress*(entry*r.entry_bps+exit_*r.exit_bps)/10000


def make_plan(prefix, t, r, mode):
    # Keep the initial trigger's absolute risk denominator for all modes.
    # Dynamic plan uses only known broken edge and completed-bar ATR.
    if mode not in MODES or len(prefix)!=t.i+(0 if mode==CONTROL else DELAY):
        raise ValueError("plan cutoff mismatch")
    common=t.ref*r.stop_fraction
    d=t.side
    if common<=0:
        return None
    if mode in MODES[:3]:
        # Re-anchor fixed plan to the delayed decision close, not to a
        # stale initial quote. The original absolute risk cap never grows.
        anchor=prefix[-1].close
        if not 0<anchor<=100:return None
        stop=anchor-d*common
        target=anchor+d*TARGET_R*common
        first=anchor+d*common
        risk=common
    else:
        anchor=prefix[-1].close
        if not 0<anchor<=100:return None
        w=prefix[-r.lookback-1:]
        if len(w)!=r.lookback+1:
            return None
        atr=sum(max(b.high-b.low,abs(b.high-a.close),abs(b.low-a.close))
                for a,b in zip(w,w[1:]))/r.lookback
        # Structural failure is beyond the breakout edge. If it lies too
        # far away, abstain rather than replace by an invented closer level.
        stop=t.edge-d*.25*atr
        risk=d*(anchor-stop)
        if not 0 < risk <= min(common,r.atr_cap*atr):
            return None
        target=anchor+d*TARGET_R*risk
        # Older, completed range levels can constrain the target; the
        # breakout's own 20-bar window is already beyond/behind the edge.
        older=prefix[max(0,t.i-61):t.i-21]
        past_levels=[(b.high if d==1 else b.low) for b in older]
        ahead=[d*(x-anchor) for x in past_levels if d*(x-anchor)>0]
        if ahead:target=anchor+d*min(TARGET_R*risk,min(ahead))
        first=anchor+d*min(risk,d*(target-anchor))
    if min(stop,target,first)<=0:
        return None
    return Plan(stop,target,first,common,risk)


def entry_qty(entry,p,d,r,c,capacity,stress,scale=False):
    """Check price, net R/R, gross limit and whole-lot risk budget at fill.
    Scale-out must remain viable at the first target; no fractional lot.
    Short reserve = full entry notional (simplified, not broker collateral).
    """
    if not 0 < entry <= 100:
        return 0,"price"
    raw=d*(entry-p.stop)
    if not 0<raw<=p.common+1e-9 or d*(p.target-entry)<=0:
        return 0,"risk_or_chase"
    per_risk=raw+fee(entry,p.stop,r,stress)
    reward=d*(p.target-entry)-fee(entry,p.target,r,stress)
    if reward<r.min_net_rr*per_risk:
        return 0,"cost_or_chase"
    # With two+ lots, partial 1R/2R payoff must cover modeled costs.
    # Reserve modeled entry debit alongside notional. The full modeled
    # round-trip cost is recognized in realized cash upon each exit.
    entry_reserved=entry*(1+stress*r.entry_bps/10000)
    qty=LOT*max(0,floor(min(c.trade_risk/per_risk,capacity/entry_reserved)/LOT))
    if qty<LOT:
        return 0,"capital_or_lot"
    if scale and qty>=2*LOT and d*(p.target-p.first)>1e-9:
        half=(qty//(2*LOT))*LOT
        if d*(p.first-entry)<=0:
            return 0,"scale_chase"
        reward1=d*(p.first-entry)-fee(entry,p.first,r,stress)
        if (half*reward1+(qty-half)*reward)<r.min_net_rr*qty*per_risk:
            return 0,"scale_cost"
    return qty,"admitted"


def advance(pos,b,prefix,mode,r,stress):
    """Return executed exits and mutate open research position only.
    Stop wins a same-bar stop/target ambiguity; a gap through the stop uses
    adverse open. Never retroactively apply a tightened stop.
    """
    d=pos.side
    hit_stop=b.low<=pos.stop if d==1 else b.high>=pos.stop
    hit_target=b.high>=pos.target if d==1 else b.low<=pos.target
    hit_first=b.high>=pos.first if d==1 else b.low<=pos.first
    fills=[]
    def close(qty,price,reason):
        if qty<=0 or qty>pos.qty:
            raise AssertionError("invalid exit")
        net=qty*(d*(price-pos.entry)-fee(pos.entry,price,r,stress))
        pos.qty-=qty;pos.net+=net
        fills.append((qty,net,reason))
    if hit_stop:
        close(pos.qty,min(pos.stop,b.open) if d==1 else max(pos.stop,b.open),"stop")
        return fills
    if mode=="confirm_scale" and not pos.scaled and pos.initial_qty>=2*LOT and d*(pos.target-pos.first)>1e-9 and hit_first:
        close((pos.initial_qty//(2*LOT))*LOT,pos.first,"partial")
        pos.scaled=True
    if hit_target and pos.qty:
        close(pos.qty,pos.target,"target")
    if not pos.qty:
        return fills
    if len(prefix)-pos.i>=r.max_hold or len(prefix)==260:
        close(pos.qty,b.close,"time")
    elif mode in ("confirm_trail","confirm_scale"):
        if d*(b.close-pos.entry)>=pos.risk:
            window=prefix[-3:]
            structural=min(x.low for x in window) if d==1 else max(x.high for x in window)
            # Never widen stop; update only for the NEXT bar.
            new=max(pos.stop,structural) if d==1 else min(pos.stop,structural)
            pos.stop=new
    return fills


def _eligible(e,d):
    return e.long_allowed if d==1 else e.short_allowed


def evaluate(days,r,c,mode,stress=1.):
    """Portfolio-equity budget example (not a broker margin or fill model).
    Simultaneous entries reserve before any exits within that bar; only
    realized proceeds may be reused next minute. Tie-break by stock code
    predeclared, never by future returns. One open position per symbol.
    """
    validate_rules(r);validate_capital(c)
    if mode not in MODES or not finite(stress) or not 1<=stress<=5:
        raise ValueError("mode or cost stress")
    by_date=defaultdict(list);seen=set()
    for item in days:
        dt=validate_session(item.session);e=item.eligibility
        k=(e.symbol,dt)
        if k in seen or dt!=e.day:raise ValueError("invalid session identity")
        seen.add(k);by_date[dt].append(item)
    capital=c.initial;realized_peak=capital;dd=peak_gross=0.
    outcomes=[];common_rs=[];daily={};counts=Counter()
    for day,items in sorted(by_date.items()):
        items=sorted(items,key=lambda x:x.eligibility.symbol)
        start_capital=capital;positions={};events=defaultdict(list)
        for item in items:
            sym=item.eligibility.symbol;bars=item.session.bars
            for i in SLOTS:
                counts["slots"]+=1
                t=trigger(bars[:i],i)
                if t is None:counts["no_breakout"]+=1;continue
                if not _eligible(item.eligibility,t.side):
                    counts["eligibility_excluded"]+=1;continue
                # Generate execution event at its actual information cutoff.
                j=i if mode==CONTROL else i+DELAY
                events[j].append((sym,t))
        series={x.eligibility.symbol:x.session.bars for x in items}
        for i in range(260):
            for sym,t in sorted(events[i],key=lambda x:x[0]):
                bars=series[sym];prefix=bars[:i];b=bars[i]
                if mode not in MODES[:2]:
                    state=confirmation(prefix,t)
                    counts["confirmation_"+state]+=1
                    prev_volume=median(x.volume for x in prefix[t.i-21:t.i-1])
                    continued_volume=sum(x.volume for x in prefix[t.i:t.i+DELAY])/DELAY
                    counts["volume_held" if continued_volume>=prev_volume else "volume_faded"]+=1
                    if state!="continuation":
                        counts["confirmation_rejected"]+=1;continue
                if sym in positions:
                    counts["occupied"]+=1;continue
                if len(positions)>=c.positions:
                    counts["position_cap"]+=1;continue
                p=make_plan(prefix,t,r,mode)
                if p is None:counts["structure_cap"]+=1;continue
                gross=sum(v.entry*v.qty for v in positions.values())
                # Explicit per-position risk and count cap bound planned
                # aggregate initial risk. Gaps can exceed planned risk.
                # No credit for unrealized gains.
                reserved=gross*(1+stress*r.entry_bps/10000)
                capacity=min(c.gross_cap,max(0.,capital))-reserved
                qty,why=entry_qty(b.open,p,t.side,r,c,capacity,stress,mode=="confirm_scale")
                if not qty:counts[why]+=1;continue
                positions[sym]=Position(i,t.side,b.open,p.stop,p.target,p.first,
                                        p.common,p.risk,qty,qty)
                peak_gross=max(peak_gross,gross+qty*b.open)
                counts["entries"]+=1
                if mode=="confirm_scale" and (qty<2*LOT or t.side*(p.target-p.first)<=1e-9):
                    counts["scale_full_exit_fallback"]+=1
            # Entry pass complete; no intra-bar capital look-ahead.
            same_minute=0.
            for sym,pos in list(positions.items()):
                bars=series[sym]
                for qty,net,reason in advance(pos,bars[i],bars[:i+1],mode,r,stress):
                    same_minute+=net;counts["exit_"+reason]+=1
                if not pos.qty:
                    outcomes.append(pos.net);common_rs.append(pos.net/(pos.common*pos.initial_qty))
                    del positions[sym]
            capital+=same_minute;realized_peak=max(realized_peak,capital)
            dd=max(dd,realized_peak-capital)
        if positions:raise AssertionError("overnight position")
        daily[day]=(capital-start_capital)/c.initial
    n=len(outcomes)
    # No trade is zero on the common opportunity denominator.
    if counts["entries"]!=n:raise AssertionError("unreconciled trades")
    outcomes_keys=("no_breakout","eligibility_excluded","confirmation_rejected",
                   "occupied","position_cap","structure_cap","price","risk_or_chase",
                   "cost_or_chase","capital_or_lot","scale_chase","scale_cost","entries")
    if sum(counts[k] for k in outcomes_keys)!=counts["slots"]:
        raise AssertionError("unreconciled opportunity slots")
    return {"trades":n,"net_pnl":capital-c.initial,"common_r":sum(common_rs),
            "net_per_slot":(capital-c.initial)/counts["slots"] if counts["slots"] else None,
            "net_per_trade":sum(outcomes)/n if n else None,
            "win_rate":sum(x>0 for x in outcomes)/n if n else None,
            "realized_drawdown":dd,"peak_reserved_gross":peak_gross,
            "counts":dict(counts)},daily


def report(days,r,c,coverage,holdout,final_days):
    """Use R03 authorized data adapter; require a predeclared three-way split.
    No promotion even if quantitative screen looks good; no synthetic report.
    """
    validate_rules(r);validate_capital(c)
    base={"deploy_allowed":False,"push_allowed":False,"place_order":False,
          "source":"authorized_local_unverified","portfolio_is_broker_model":False,
          "control_is_production":False,"coverage":coverage}
    if not coverage.get("complete_coverage") or not days:
        return {**base,"status":"BLOCKED_INCOMPLETE_COVERAGE"}
    dates=sorted({x.eligibility.day for x in days})
    if (dates[-1]>=datetime.now(TW).date() or type(holdout) is not int or
        type(final_days) is not int or min(holdout,final_days,len(dates)-holdout-final_days)<20):
        return {**base,"status":"BLOCKED_SAMPLE_OR_SPLIT"}
    groups=(dates[:-holdout-final_days],dates[-holdout-final_days:-final_days],dates[-final_days:])
    blocks={}
    for name,ds in zip(("discovery","holdout","final"),groups):
        subset=[x for x in days if x.eligibility.day in set(ds)]
        metrics={};daily={};stressed={}
        for mode in MODES:
            metrics[mode],daily[mode]=evaluate(subset,r,c,mode)
            stressed[mode],_=evaluate(subset,r,c,mode,2.)
        a,b=metrics[CONTROL],metrics[CANDIDATE]
        sa,sb=stressed[CONTROL],stressed[CANDIDATE]
        lower=_paired_lower([daily[CANDIDATE][d]-daily[CONTROL][d] for d in ds])
        checks={"sample":min(a["trades"],b["trades"])>=100,
                "positive_vs_control_and_cash":b["net_pnl"]>max(0,a["net_pnl"]),
                "drawdown":b["realized_drawdown"]<=a["realized_drawdown"],
                "paired_lower":lower is not None and lower>0,
                "stress":sb["trades"]>=100 and sb["net_pnl"]>max(0,sa["net_pnl"])
                          and sb["realized_drawdown"]<=sa["realized_drawdown"]}
        blocks[name]={"days":len(ds),"metrics":metrics,"stress_2x":stressed,
                      "paired_daily_return_lower":lower,"checks":checks,"pass":all(checks.values())}
    passed=all(x["pass"] for x in blocks.values())
    return {**base,"status":"EVIDENCE_REVIEW_REQUIRED" if passed else "NO_PROMOTION",
            "frozen_candidate":CANDIDATE,"blocks":blocks,"numeric_screen_passed":passed}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--manifest",required=True)
    p.add_argument("--historical-json-dir",required=True)
    p.add_argument("--confirm-authorized-point-in-time",action="store_true")
    for k in ("stop-fraction","atr-cap","min-net-rr","entry-bps","exit-bps",
              "capital","gross-cap","trade-risk"):
        p.add_argument("--"+k,type=float,required=True)
    for k in ("lookback","max-hold","holdout","final-days","positions"):
        p.add_argument("--"+k,type=int,required=True)
    a=p.parse_args()
    try:
        if not a.confirm_authorized_point_in_time:raise ValueError("authorization required")
        r=Rules(a.stop_fraction,a.atr_cap,a.lookback,a.min_net_rr,a.max_hold,a.entry_bps,a.exit_bps)
        c=Capital(a.capital,a.gross_cap,a.trade_risk,a.positions)
        ds,q=load_local(a.manifest,a.historical_json_dir)
        out=report(ds,r,c,q,a.holdout,a.final_days)
        print(json.dumps(out,allow_nan=False))
        return 2 if out["status"].startswith("BLOCKED") else 0
    except (OSError,ValueError,TypeError,OverflowError,AttributeError,KeyError):
        print(json.dumps({"status":"BLOCKED_DATA_OR_ASSUMPTIONS","deploy_allowed":False,
                          "push_allowed":False,"place_order":False}))
        return 2

if __name__=="__main__":raise SystemExit(main())

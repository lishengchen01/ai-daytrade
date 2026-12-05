"""Shared five-path synthetic replay. No live imports, orders or notifications."""
from dataclasses import dataclass
from datetime import datetime
from v1071.strategy import numeric
from v109.independent_m1_research import build_snapshot
from v109.smc_ob_study import study_snapshot,daily_pair,NAME

PATHS=("opening_range_breakout","rolling_structure_breakout","relative_volume_breakout","bar_vwap_pullback",NAME)

@dataclass(frozen=True)
class Assumptions:
    stop_fraction: float
    reward_r: float
    max_hold: int
    entry_bps: float
    exit_bps: float
    initial_equity: float

def validate(a):
    if type(a) is not Assumptions or not all(numeric(x) for x in
       (a.stop_fraction,a.reward_r,a.entry_bps,a.exit_bps,a.initial_equity)):
        raise ValueError("explicit assumptions required")
    if not (0<a.stop_fraction<1 and 0<a.reward_r and a.stop_fraction*a.reward_r<1
        and 0<=a.entry_bps<10000 and 0<=a.exit_bps<10000
        and a.initial_equity>0 and type(a.max_hold) is int and 1<=a.max_hold<=270):
        raise ValueError("invalid assumptions")

def _simulate(bars, events, a, path):
    """One synthetic unit, one position at a time, no compounding.
    Signals at previous bar close; entry next open, stop-first if both hit.
    Adverse stop gap fills at open; target never gets favorable gap uplift.
    Cost = explicit per-side all-in bps on fill value. No fill probability.
    """
    trades=[]; position=None; conflicts=0
    for i,b in enumerate(bars):
        if position is None and i>0:
            choices=[(side,names) for side,names in events.get(i,())
                     if path=="combined" or path in names]
            if len(choices)>1:
                conflicts+=1
            elif choices:
                side,names=choices[0];d=1 if side=="LONG" else -1
                entry=b.open;r=entry*a.stop_fraction
                position=(i,d,entry,r,entry-d*r,entry+d*r*a.reward_r,names)
        if position is None:continue
        start,d,entry,r,stop,target,names=position
        stop_hit=b.low<=stop if d==1 else b.high>=stop
        target_hit=b.high>=target if d==1 else b.low<=target
        if stop_hit:
            price=min(stop,b.open) if d==1 else max(stop,b.open)
            reason="stop"
        elif target_hit:
            price=target;reason="target"
        elif i-start+1>=a.max_hold or i==len(bars)-1:
            price=b.close;reason="time"
        else:continue
        gross=d*(price-entry)
        cost=(entry*a.entry_bps+price*a.exit_bps)/10000
        trades.append({"gross":gross,"cost":cost,"net":gross-cost,
                       "net_r":(gross-cost)/r,"reason":reason})
        position=None
    return _metrics(trades,a.initial_equity,conflicts)

def _metrics(trades,initial,conflicts):
    n=len(trades); wins=[t["net"] for t in trades if t["net"]>0]
    losses=[-t["net"] for t in trades if t["net"]<0]
    net=sum(t["net"] for t in trades)
    equity=peak=initial; dd=0.0
    for t in trades:
        equity+=t["net"];peak=max(peak,equity)
        dd=max(dd,(peak-equity)/peak)
    return {"trades":n,"win_rate":len(wins)/n if n else None,
            "gross":sum(t["gross"] for t in trades),"cost":sum(t["cost"] for t in trades),
            "net":net,"expectancy":net/n if n else None,
            "expectancy_r":sum(t["net_r"] for t in trades)/n if n else None,
            "profit_factor":sum(wins)/sum(losses) if losses else None,
            "profit_factor_status":"defined" if losses else "no_losses" if wins else "no_wins_or_losses",
            "avg_win_loss":(sum(wins)/len(wins))/(sum(losses)/len(losses)) if wins and losses else None,
            "realized_max_drawdown_fraction":dd,"conflict_skips":conflicts}

def prepare_events(payload,daily,end,*,benchmark=None,extra_rules=None,sector_payloads=None,target_sector=None,final_rules=None):
    """Only synthetic session prefix; five independent books plus a combined
    same-symbol book (same side grouped, opposite side conflicts skipped).
    No portfolio cash/margin model or cross-symbol reservation yet.
    """
    snap=build_snapshot(payload,end);daily_pair(daily,snap.closed_at.date())
    bars=snap.get(1);events={}
    paths=PATHS
    if (benchmark is None)!=(extra_rules is None):raise ValueError('paired benchmark and rules required')
    if benchmark is not None:
        from v109.extended_patterns import EXTRA_PATHS,extra_patterns,validate_rules
        validate_rules(extra_rules)
        bs=build_snapshot(benchmark,end)
        if tuple(b.start for b in bs.get(1))!=tuple(b.start for b in bars):raise ValueError('unaligned benchmark')
        paths=PATHS+EXTRA_PATHS
    final_enabled=any(x is not None for x in (sector_payloads,target_sector,final_rules))
    if final_enabled:
        from v109.final_patterns import FINAL_PATHS,final_patterns,sector_snapshots,validate_final
        if benchmark is None or any(x is None for x in (sector_payloads,target_sector,final_rules)):
            raise ValueError("nine-path context incomplete")
        validate_final(final_rules)
        ss=sector_snapshots(sector_payloads,end)
        if target_sector not in ss or any(tuple(b.start for b in x.get(1))!=tuple(b.start for b in bars) for x in ss.values()):
            raise ValueError("unaligned sector context")
        paths+=FINAL_PATHS
    # The prefix ends exactly at the signal bar close; the next bar is not
    # visible to the strategy. The final bar has no next-bar entry.
    for i in range(1,len(bars)):
        cutoff=bars[i].start
        prefix={"sample":True,"data":[r for r in payload["data"]
                    if datetime.fromisoformat(r["date"])<cutoff]}
        sp=build_snapshot(prefix,cutoff)
        out=study_snapshot(sp,daily)
        groups={side:list(names) for side,names in out["hypotheses"]}
        if benchmark is not None:
            bp=build_snapshot(benchmark,cutoff)
            for side,name in extra_patterns(sp,bp,extra_rules):
                groups.setdefault(side,[]).append(name)
        if final_enabled:
            sectors=sector_snapshots(sector_payloads,cutoff)
            for side,name in final_patterns(sp,sectors,target_sector,final_rules):
                groups.setdefault(side,[]).append(name)
        if groups:events[i]=tuple((side,tuple(groups[side])) for side in ("LONG","SHORT") if side in groups)
    return bars,events,paths

def replay(payload,daily,end,a,*,benchmark=None,extra_rules=None,sector_payloads=None,target_sector=None,final_rules=None):
    validate(a)
    bars,events,paths=prepare_events(payload,daily,end,benchmark=benchmark,extra_rules=extra_rules,sector_payloads=sector_payloads,target_sector=target_sector,final_rules=final_rules)
    from v109.research_diagnostics import overlap
    combined=_simulate(bars,events,a,"combined")
    omitted={}
    for p in paths:
        filtered={i:tuple((side,tuple(n for n in names if n!=p))
                         for side,names in groups if any(n!=p for n in names))
                  for i,groups in events.items()}
        alternative=_simulate(bars,filtered,a,"combined")
        omitted[p]={"without_path":alternative,
                    "net_delta_with_path":combined["net"]-alternative["net"],
                    "trade_count_delta_with_path":combined["trades"]-alternative["trades"]}
    return {"sample":True,"direction":"WAIT","push_allowed":False,"place_order":False,
            "signal_overlap":overlap(events,paths=paths),"leave_one_path_out":omitted,
            "per_path":{p:_simulate(bars,events,a,p) for p in paths},
            "combined":combined,
            "closed_bars":len(bars),"signal_bars":len(events)}

"""Paired research-only context-gate ablation on a predeclared event universe.
No production component, market data access, profitability or dispatch.
A caller must construct point-in-time event evidence on its own lawful data.
"""
from collections import Counter
from datetime import datetime
from v109.r12_live_diagnostics import TW, START, END

SAFETY=("data_verified","freshness_verified","daytrade_eligibility_verified",
        "personal_authorization_verified","price_limit_verified","risk_verified")
# Frozen trajectory definitions are supplied by prior independent evaluation,
# not inferred from marginal gate counts or manufactured missing candles.
PATHS={"direct_breakout":"breakout","breakout_retest":"breakout",
       "trend_pullback_resume":"pullback","bar_vwap_pullback":"pullback",
       "range_mean_reversion":"reversal","smc_sweep_ob_retest":"reversal"}
CONTEXT=("market_alignment","sector_alignment")
MODES={"strict_both":CONTEXT,"market_only":CONTEXT[:1],
       "sector_only":CONTEXT[1:],"context_descriptive":()}
def _flag(value):
    if value is not True and value is not False and value is not None:
        raise ValueError("tri-state flags required")
    return value

def summarize(events):
    """Exactly one event per predeclared symbol/time/side; no absent row
    imputation, no double counting a family, no decisions from aggregate logs.
    Counts only, not realized fills or strategy returns. Unknown safety vetoes
    every mode; unknown context cannot satisfy a mode that requires it.
    """
    seen=set();positive={};parsed=[]
    for e in events:
        if not isinstance(e,dict):raise ValueError("event schema")
        s=e.get("symbol");side=e.get("side")
        if not isinstance(s,str) or len(s)!=4 or not s.isascii() or not s.isdigit() or side not in ("LONG","SHORT"):
            raise ValueError("event identity")
        at=datetime.fromisoformat(e["slot"])
        if at.utcoffset() is None:raise ValueError("timezone")
        at=at.astimezone(TW)
        if at.second or at.microsecond or at.weekday()>=5 or not START<=at.time()<=END:
            raise ValueError("slot")
        ident=(s,at,side)
        if ident in seen:raise ValueError("duplicate event")
        seen.add(ident)
        data=e.get("evidence")
        if not isinstance(data,dict) or set(data)!=set(SAFETY+CONTEXT):
            raise ValueError("complete explicit evidence required; use None for unknown")
        data={k:_flag(v) for k,v in data.items()}
        paths=e.get("paths")
        if not isinstance(paths,dict) or set(paths)!=set(PATHS):
            raise ValueError("all predeclared independent paths must be represented")
        paths={k:_flag(v) for k,v in paths.items()}
        parsed.append((ident,data,paths))
        if any(v is True for v in paths.values()):positive.setdefault((s,at),set()).add(side)
    counts=Counter();per_mode={m:Counter() for m in MODES};families=Counter()
    for (s,at,side),data,paths in parsed:
        counts["event_opportunities"]+=1
        unknown_safety=any(data[k] is None for k in SAFETY)
        failed_safety=any(data[k] is False for k in SAFETY)
        hits={PATHS[k] for k,v in paths.items() if v is True}
        unknown_paths=any(v is None for v in paths.values())
        opposite=len(positive.get((s,at),()))>1
        # Direction conflict only when both sides have a positive hypothesis.
        # Neither side becomes a research candidate under any context mask.
        if opposite:counts["direction_conflict_events"]+=1
        if unknown_safety:counts["unknown_safety_events"]+=1
        if failed_safety:counts["failed_safety_events"]+=1
        if unknown_paths:counts["path_evidence_incomplete"]+=1
        if any(data[k] is None for k in CONTEXT):counts["context_unknown_events"]+=1
        if unknown_safety or failed_safety or unknown_paths or opposite or not hits:continue
        counts["paired_safe_setup_events"]+=1
        families.update(hits)
        base=all(data[k] is True for k in CONTEXT)
        for name,required in MODES.items():
            if all(data[k] is True for k in required):
                per_mode[name]["admitted_events"]+=1
                if not base:per_mode[name]["additional_vs_strict"]+=1
            else:per_mode[name]["context_blocked_events"]+=1
    return {"policy":"R12/paired-context-ablation-research-v1","counts":dict(counts),
            "modes":{k:dict(v) for k,v in per_mode.items()},"family_occurrences":dict(families),
            "point_in_time_evidence_independently_verified":False,
            "strategy_performance_measured":False,"deploy_allowed":False,
            "push_allowed":False,"order_placed":False}

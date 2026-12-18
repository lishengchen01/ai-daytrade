"""Synthetic-only reconciliation: one event per direction, no correlated votes.

Families are conservative research groupings, not empirically independent
predictors. Context is one descriptive dimension, never automatic admission.
"""
from v109.parallel_candidates import ALL_PATHS, parallel
from v109.market_heat_flow import PATHS as NEW_PATHS, evaluate, validate_rules
from v109.missed_opportunity import AUX, SAFETY

FAMILIES = {
    "opening_range_breakout": "breakout",
    "rolling_structure_breakout": "breakout",
    "relative_volume_breakout": "breakout",
    "heat_range": "breakout",
    "warrant_cash_flow": "breakout",
    "overnight_sell_pressure": "breakout",
    "bar_vwap_pullback": "pullback",
    "trend_pullback_resume": "pullback",
    "smc_sweep_ob_retest": "sweep_reversal",
    "range_mean_reversion": "range_reversal",
    "relative_strength_cross": "relative_context",
    "sector_rank_rotation": "relative_context",
}
assert set(FAMILIES) == set(ALL_PATHS + NEW_PATHS)

def reconcile(groups, evidence):
    """Group same-bar hypotheses, never add votes for overlapping patterns.
    Safety flags are caller-supplied fixture facts; unknown fails closed.
    Auxiliary context is reported separately, not a universal veto.
    """
    if not isinstance(evidence, dict) or set(evidence)-{"LONG","SHORT"}:
        raise ValueError("direction-specific fixture evidence required")
    for row in evidence.values():
        if not isinstance(row, dict) or set(row)-set(AUX+SAFETY) or any(
                x is not True and x is not False and x is not None for x in row.values()):
            raise ValueError("invalid fixture evidence")
    grouped = {}
    for side, names in groups:
        if side not in ("LONG", "SHORT") or not names:
            raise ValueError("invalid hypothesis")
        for name in names:
            if name not in FAMILIES:
                raise ValueError("unknown path")
            grouped.setdefault(side, set()).add(name)
    conflict = len(grouped) > 1
    events = []
    for side in ("LONG", "SHORT"):
        if side not in grouped:
            continue
        names = sorted(grouped[side])
        families = {}
        for name in names:
            families.setdefault(FAMILIES[name], []).append(name)
        row = evidence.get(side,{})
        context = [row.get(k) for k in ("market_alignment", "sector_alignment")]
        known = [v for v in context if v is not None]
        alignment = ("unknown" if not known else "mixed" if len(set(known)) > 1
                     else "supportive" if known[0] else "adverse")
        failed = [k for k in SAFETY if row.get(k) is not True]
        events.append({"side":side,"paths":names,"families":families,
                       "raw_path_count":len(names),"family_count":len(families),
                       "overlapping_paths":len(names)-len(families),
                       "market_sector_context":alignment,
                       "market_sector_complete":len(known)==2,
                       "other_context":{k:row.get(k) for k in AUX[2:]},
                       "safety_blocked":failed,
                       "research_candidate":not conflict and not failed,
                       "strict_aux_candidate":not conflict and not failed and all(row.get(k) is True for k in AUX)})
    return {"sample":True,"direction":"WAIT","events":events,"direction_conflict":conflict,
            "push_allowed":False,"trade_action_enabled":False,"place_order":False,
            "performance_measured":False}

def study(payload, symbol, cutoff, *, evidence, context=None, heat_rules=None,
          meta=None, warrant_rows=None, overnight=None):
    base = parallel(payload, cutoff, **(context or {}))
    groups = list(base["hypotheses"])
    unavailable = dict(base["unavailable_context"])
    if heat_rules is not None:
        validate_rules(heat_rules)
    for path, key, value, result_key in zip(NEW_PATHS,
            ("meta","warrant_rows","overnight"),(meta,warrant_rows,overnight),
            ("heat","warrant_pressure","prior_concentration_proxy")):
        if heat_rules is None or value is None:
            unavailable[path] = "missing_rules_or_context"
            continue
        try:
            new = evaluate(payload,symbol,cutoff,heat_rules,**{key:value})
            if new[result_key] is None:
                unavailable[path] = "unavailable_context"
            for side,name in new["hypotheses"]:
                groups.append((side,(name,)))
        except (ValueError,TypeError,KeyError,AttributeError,OverflowError):
            unavailable[path] = "invalid_context"
    return {**reconcile(groups,evidence),"unavailable_context":unavailable,
            "closed_at":base["closed_at"]}

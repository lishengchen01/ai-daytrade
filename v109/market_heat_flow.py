"""Three independent synthetic-only hypotheses. No API, persistence, push or orders.

Input timestamps are explicit Asia/Taipei session cutoffs. Turnover is a share
fraction, not transaction value; reference curve is a prior-session *same
minute* cumulative turnover fraction. Flow is a fixture, never inferred from
dealer trades. Keep all experimental rules separate from the live scanner.
"""
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from statistics import median

from v1071.strategy import TW, numeric
from v109.independent_m1_research import build_snapshot
from v109.shared_replay import prepare_events, _simulate, validate
from v109.robustness_study import walk_forward_windows

PATHS = ("heat_range", "warrant_cash_flow", "overnight_sell_pressure")
BASELINE = "price_breakout_control"


@dataclass(frozen=True)
class Rules:
    min_turnover: float
    min_relative_turnover: float
    min_amplitude: float
    min_warrant_pressure: float
    min_prior_concentration: float
    lookback: int = 3
    flow_max_age_min: int = 5


def validate_rules(r):
    if type(r) is not Rules or not all(numeric(v) for v in (
        r.min_turnover, r.min_relative_turnover, r.min_amplitude,
        r.min_warrant_pressure, r.min_prior_concentration
    )):
        raise ValueError("explicit finite study rules required")
    if not (0 < r.min_turnover <= 10 and r.min_relative_turnover > 1
            and 0 < r.min_amplitude < 1
            and 0 < r.min_warrant_pressure <= 1
            and 0 < r.min_prior_concentration <= 1
            and type(r.lookback) is int and 2 <= r.lookback <= 30
            and type(r.flow_max_age_min) is int and 1 <= r.flow_max_age_min <= 30):
        raise ValueError("invalid study rules")


def _time(raw):
    if not isinstance(raw, str):
        raise ValueError("timestamp required")
    parsed = datetime.fromisoformat(raw)
    if parsed.utcoffset() is None:
        raise ValueError("aware timestamp required")
    return parsed.astimezone(TW)


def _fixture_symbol(symbol):
    if not isinstance(symbol, str) or not symbol.startswith("fixture-") or len(symbol) > 80:
        raise ValueError("synthetic symbols only")


def _previous(day):
    day -= timedelta(days=1)
    while day.weekday() >= 5:
        day -= timedelta(days=1)
    return day


def _window(snap):
    day = snap.closed_at.date()
    start = snap.closed_at.replace(hour=9, minute=0, second=0, microsecond=0)
    return day, start


def _heat(snap, symbol, meta, r):
    bars = snap.get(1)
    if meta is None or not bars:
        return None
    if not isinstance(meta, dict) or meta.get("sample") is not True or meta.get("symbol") != symbol:
        raise ValueError("matching synthetic turnover metadata required")
    day, start = _window(snap)
    # References must already exist at the open; a late revision is not admissible.
    if meta.get("session_date") != day.isoformat():
        raise ValueError("wrong session")
    known = _time(meta.get("available_at"))
    if known > start:
        return None
    shares, prev = meta.get("shares_outstanding"), meta.get("previous_close")
    if not (numeric(shares) and shares > 0 and numeric(prev) and prev > 0):
        raise ValueError("positive share count and previous close required")
    if meta.get("volume_unit") != "shares":
        raise ValueError("explicit share units required")
    refs = meta.get("reference_sessions")
    if not refs:
        return None
    if not isinstance(refs, list) or len(refs) > 30:
        raise ValueError("bounded reference sessions required")
    values = []
    seen = set()
    for ref in refs:
        session = date.fromisoformat(ref["date"])
        observed = _time(ref["available_at"])
        if session in seen or session >= day or session.weekday() >= 5:
            raise ValueError("unique earlier trading-session fixtures required")
        seen.add(session)
        if observed.date() < session or (
                observed.date() == session and observed.time() < start.replace(hour=13, minute=30).time()):
            raise ValueError("reference cannot precede completed session")
        if observed > start:
            continue
        curve = ref["cumulative_turnover"]
        if not isinstance(curve, list) or len(curve) != 270:
            raise ValueError("explicit 270-point same-minute reference curve required")
        if any(not numeric(v) or v < 0 for v in curve) or any(a > b for a, b in zip(curve, curve[1:])):
            raise ValueError("invalid cumulative turnover curve")
        values.append(curve[len(bars)-1])
    if not values or median(values) <= 0:
        return None
    turnover = sum(b.volume for b in bars) / shares
    relative = turnover / median(values)
    amplitude = (max(b.high for b in bars) - min(b.low for b in bars)) / prev
    return {"turnover": turnover, "relative_turnover": relative, "amplitude": amplitude,
            "reference_count": len(values), "hot": (
                turnover >= r.min_turnover and relative >= r.min_relative_turnover
                and amplitude >= r.min_amplitude)}


def rank_heat(cohort, cutoff, rules):
    """Rank only supplied synthetic symbols, no claim of full-market coverage.
    Missing references are reported separately, not assigned a zero score.
    """
    validate_rules(rules)
    if not isinstance(cohort, dict) or not 1 <= len(cohort) <= 10000:
        raise ValueError("bounded fixture cohort required")
    ranked, missing = [], []
    for symbol, pair in cohort.items():
        _fixture_symbol(symbol)
        payload, meta = pair
        heat = _heat(build_snapshot(payload, cutoff), symbol, meta, rules)
        if heat is None:
            missing.append(symbol)
        else:
            ranked.append({"symbol": symbol, **heat})
    # Deterministic ranking with relative turnover first, then amplitude, then
    # absolute turnover. No empirically fitted weights or mandatory live filter.
    ranked.sort(key=lambda x: (-x["relative_turnover"], -x["amplitude"], -x["turnover"], x["symbol"]))
    return {"sample": True, "ranked": ranked, "missing": sorted(missing),
            "push_allowed": False, "place_order": False, "performance_measured": False}


def _visible(row, symbol, day, cutoff):
    if not isinstance(row, dict) or row.get("sample") is not True or row.get("symbol") != symbol:
        raise ValueError("matching synthetic flow fixture required")
    effective, published, observed = (_time(row.get(k)) for k in ("as_of", "published_at", "observed_at"))
    if not effective <= published <= observed or effective.date() != day:
        raise ValueError("invalid point-in-time flow")
    return effective if observed <= cutoff else None


def _warrant(rows, symbol, snap, r):
    if rows is None:
        return None
    if not isinstance(rows, (tuple, list)) or len(rows) > 300:
        raise ValueError("bounded warrant fixture sequence required")
    visible = []
    day, start = _window(snap)
    for row in rows:
        stamp = _visible(row, symbol, day, snap.closed_at)
        if stamp is None or stamp < start or snap.closed_at-stamp > timedelta(minutes=r.flow_max_age_min):
            continue
        if row.get("scope") != "investor_only_excluding_dealer":
            continue
        call, put, total = (row.get(k) for k in ("call_net_value", "put_net_value", "total_traded_value"))
        if not all(numeric(v) for v in (call, put, total)) or total <= 0 or abs(call)+abs(put) > total:
            raise ValueError("invalid comparable warrant flow")
        visible.append((stamp, (call-put)/total))
    if len({t for t, _ in visible}) != len(visible):
        raise ValueError("duplicate warrant timestamps")
    return max(visible)[1] if visible else None


def _overnight(row, symbol, snap):
    if row is None:
        return None
    day, _ = _window(snap)
    previous = _previous(day)
    stamp = _visible(row, symbol, previous, snap.closed_at)
    if stamp is None:
        return None
    if stamp.hour*60+stamp.minute < 13*60+30:
        raise ValueError("prior completed session required")
    # This is explicitly a *proxy*, not identity or certainty of future selling.
    if row.get("scope") != "prior_session_concentration_proxy":
        return None
    share = row.get("net_buy_share_of_volume")
    if not numeric(share) or not -1 <= share <= 1:
        raise ValueError("invalid concentration fraction")
    return share


def evaluate(payload, symbol, cutoff, rules, *, meta=None, warrant_rows=None, overnight=None):
    """Point-in-time hypotheses; each path is independent of the other two."""
    _fixture_symbol(symbol)
    validate_rules(rules)
    snap = build_snapshot(payload, cutoff)
    bars = snap.get(1)
    heat = _heat(snap, symbol, meta, rules)
    pressure = _warrant(warrant_rows, symbol, snap, rules)
    concentration = _overnight(overnight, symbol, snap)
    direction = None
    n = rules.lookback
    if len(bars) >= n+1:
        prior, last = bars[-n-1:-1], bars[-1]
        if last.close > max(b.high for b in prior):
            direction = "LONG"
        elif last.close < min(b.low for b in prior):
            direction = "SHORT"
    hits = []
    if direction and heat is not None and heat["hot"]:
        hits.append((direction, PATHS[0]))
    if direction == "LONG" and pressure is not None and pressure >= rules.min_warrant_pressure:
        hits.append(("LONG", PATHS[1]))
    if (direction == "SHORT" and concentration is not None and concentration >= rules.min_prior_concentration
            and bars[-1].close < bars[0].open):
        hits.append(("SHORT", PATHS[2]))
    return {"sample": True, "direction": "WAIT", "hypotheses": tuple(hits),
            "control_direction": direction, "heat": heat, "warrant_pressure": pressure,
            "prior_concentration_proxy": concentration,
            "push_allowed": False, "trade_action_enabled": False, "place_order": False,
            "performance_measured": False}


def replay(payload, daily, symbol, end, assumptions, rules, *, meta=None, warrant_rows=None,
           overnight=None, existing_context=None):
    """Compare isolated new patterns, price-only control and unchanged old book.
    Use existing next-open/stop-first/time-exit accounting and explicit all-in
    costs. Every entry uses only information visible at preceding bar close.
    """
    validate(assumptions)
    validate_rules(rules)
    context = {} if existing_context is None else existing_context
    bars, old_events, old_paths = prepare_events(payload, daily, end, **context)
    new_events, control_events = {}, {}
    coverage = {p: 0 for p in PATHS}
    matched_control = {p: {} for p in PATHS}
    combined = {}
    for i in range(1, len(bars)):
        cutoff = bars[i].start
        out = evaluate(payload, symbol, cutoff, rules, meta=meta,
                       warrant_rows=warrant_rows, overnight=overnight)
        available = (out["heat"] is not None, out["warrant_pressure"] is not None,
                     out["prior_concentration_proxy"] is not None)
        for p, present in zip(PATHS, available):
            coverage[p] += present
            # Matched controls use the same availability and direction universe,
            # without requiring high heat or favorable flow.
            side = out["control_direction"]
            allowed = (p == PATHS[0] or p == PATHS[1] and side == "LONG" or
                       p == PATHS[2] and side == "SHORT" and bars[i-1].close < bars[0].open)
            if present and side and allowed:
                matched_control[p][i] = ((side, (BASELINE,)),)
        if out["control_direction"]:
            control_events[i] = ((out["control_direction"], (BASELINE,)),)
        groups = {}
        for side, p in out["hypotheses"]:
            groups.setdefault(side, []).append(p)
        if groups:
            new_events[i] = tuple((s, tuple(groups[s])) for s in ("LONG", "SHORT") if s in groups)
        for side, names in old_events.get(i, ()):
            groups.setdefault(side, []).extend(names)
        if groups:
            combined[i] = tuple((s, tuple(groups[s])) for s in ("LONG", "SHORT") if s in groups)
    old = _simulate(bars, old_events, assumptions, "combined")
    both = _simulate(bars, combined, assumptions, "combined")
    return {"sample": True, "direction": "WAIT", "push_allowed": False, "place_order": False,
            "deploy_allowed": False, "performance_measured": False,
            "old_path_count": len(old_paths), "decision_bars": max(len(bars)-1, 0),
            "available_decisions": coverage, "baseline": _simulate(bars, control_events, assumptions, BASELINE),
            "matched_controls": {p: _simulate(bars, e, assumptions, BASELINE) for p,e in matched_control.items()},
            "new_paths": {p: _simulate(bars, new_events, assumptions, p) for p in PATHS},
            "old_combined": old, "old_plus_new": both, "net_delta": both["net"]-old["net"]}


def forward_report(sessions, assumptions, rules, *, train_size, test_size):
    """Chronological synthetic holdout; frozen rules, never fit or promote.
    Report each session separately, not a portfolio or live market backtest.
    """
    validate(assumptions); validate_rules(rules)
    if not isinstance(sessions, (list, tuple)) or len(sessions) > 60:
        raise ValueError("bounded fixture sessions required")
    days = []
    contract = None
    for s in sessions:
        end = s["end"]
        if not isinstance(end, datetime) or end.utcoffset() is None:
            raise ValueError("aware session end required")
        if s["payload"].get("sample") is not True or s["daily"].get("sample") is not True:
            raise ValueError("synthetic only")
        ctx = s.get("existing_context") or {}
        spec = (s["symbol"], ctx.get("extra_rules"), ctx.get("final_rules"),
                ctx.get("target_sector"), ctx.get("benchmark") is not None,
                ctx.get("sector_payloads") is not None)
        if contract is None:
            contract = spec
        elif spec != contract:
            raise ValueError("symbol and existing comparison rules must remain frozen")
        days.append(end.astimezone(TW).date())
    plan = walk_forward_windows(days, train_size=train_size, test_size=test_size)
    by_day = dict(zip(days, sessions))
    return {"sample": True, "performance_measured": False, "push_allowed": False,
            "place_order": False, "deploy_allowed": False, "optimization_performed": False,
            "folds": [{"train_dates": [d.isoformat() for d in f["train"]],
                       "held_out": [{"date": d.isoformat(),
                                    "report": replay(**by_day[d], assumptions=assumptions, rules=rules)}
                                    for d in f["test"]]} for f in plan["folds"]],
            "unused_tail": [d.isoformat() for d in plan["unused_tail"]]}

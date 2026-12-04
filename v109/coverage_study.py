"""OFFLINE coverage study. Synthetic or expressly authorized inputs only.

Not imported by the live scanner. No network, storage, secrets, push, broker
actions, new selection policy or production configuration. Coverage is NOT
signal frequency, trading performance or an estimate of either.
"""
from datetime import date, datetime, time, timedelta
import math

BASE_REQUESTS = 2  # index ticker and quote
MAX_PER_CANDIDATE = 6  # ticker + sector list + 2 peers + quote + candles
EXISTING_LOCAL_LIMIT = 45
ANCHORS = 2
PER_ROUND = 5
SESSION_START = time(9, 7)
SESSION_END = time(13, 20)


def request_bound(n):
    if type(n) is not int or n < 0:
        raise ValueError("invalid candidate count")
    return BASE_REQUESTS + MAX_PER_CANDIDATE * n


def _number(v):
    return type(v) in (int, float) and math.isfinite(v)


def pool(rows, trading_day):
    """Same prior weekday and numeric prefilter; reject ambiguous duplicates.

    This models the present prefilter; it deliberately does not infer holidays
    or authorize any production universe changes.
    """
    if type(trading_day) is not date or trading_day.weekday() >= 5:
        return []
    expected = trading_day - timedelta(days=1)
    while expected.weekday() >= 5:
        expected -= timedelta(days=1)
    if not isinstance(rows, (list, tuple)):
        return []
    valid = [r for r in rows if isinstance(r, dict)
             and isinstance(r.get("date"), str)
             and r["date"] < trading_day.isoformat()
             and isinstance(r.get("symbol"), str)
             and r["symbol"].isdigit() and len(r["symbol"]) in (4, 5, 6)
             and _number(r.get("volume")) and r["volume"] > 0]
    if not valid or max(r["date"] for r in valid) != expected.isoformat():
        return []
    previous = [r for r in valid if r["date"] == expected.isoformat()]
    seen = set()
    for r in previous:
        if r["symbol"] in seen:
            return []
        seen.add(r["symbol"])
    eligible = [r for r in previous if _number(r.get("change"))
                and 2 <= abs(r["change"]) <= 4 and r["volume"] >= 500]
    return sorted(eligible, key=lambda r: -r["volume"])


def rotation(ranked, slot, *, n=PER_ROUND, anchors=ANCHORS):
    """Keep two highest-volume entries, rotate others with no added calls.

    Input ranking is fixed for the simulated session. Do not call this a
    verified candidate or alter a real scan using this module.
    """
    if type(slot) is not int or slot < 0:
        raise ValueError("invalid slot")
    if (type(n) is not int or type(anchors) is not int or
        not 0 <= anchors < n or request_bound(n) > EXISTING_LOCAL_LIMIT):
        raise ValueError("invalid budget")
    if len(ranked) <= n:
        return list(ranked)
    fixed = list(ranked[:anchors])
    rest = list(ranked[anchors:])
    width = n - anchors
    start = (slot * width) % len(rest)
    return fixed + [rest[(start+i) % len(rest)] for i in range(width)]


def slot_at(now):
    if not isinstance(now, datetime) or now.tzinfo is None:
        return None
    # Research clock must already be explicitly Taiwan-local (+08:00).
    if now.utcoffset() != timedelta(hours=8) or now.weekday() >= 5:
        return None
    if not SESSION_START <= now.time() <= SESSION_END:
        return None
    return ((now.hour*60 + now.minute) - (9*60 + 7)) // 5


def compare(ranked, rounds):
    """Return aggregate synthetic coverage, never names or prices."""
    if type(rounds) is not int or not 0 <= rounds <= 51:
        raise ValueError("invalid round count")
    baseline, proposed = set(), set()
    for slot in range(rounds):
        baseline.update(r["symbol"] for r in ranked[:PER_ROUND])
        proposed.update(r["symbol"] for r in rotation(ranked, slot))
    return {"pool_count": len(ranked), "rounds": rounds,
            "fixed_unique": len(baseline), "rotating_unique": len(proposed),
            "requests_per_round_bound": request_bound(min(PER_ROUND, len(ranked)))}


def overlap(check_rows, gate_names):
    """Offline co-failure study; no missing or malformed row counts as passing.

    Requires per-example complete booleans; marginal aggregate counts alone
    cannot establish overlap. Returns only counts; no stock or market data.
    """
    names = tuple(gate_names)
    if not names or len(set(names)) != len(names):
        raise ValueError("invalid gates")
    fail = dict.fromkeys(names, 0)
    pair = {(a,b):0 for i,a in enumerate(names) for b in names[i+1:]}
    valid = invalid = all_pass = 0
    for row in check_rows:
        if not isinstance(row, dict) or any(type(row.get(k)) is not bool for k in names):
            invalid += 1
            continue
        valid += 1
        failed = [k for k in names if row[k] is False]
        all_pass += not failed
        for k in failed:
            fail[k] += 1
        for i,a in enumerate(failed):
            for b in failed[i+1:]:
                pair[(a,b)] += 1
    return {"valid":valid,"invalid":invalid,"all_pass":all_pass,
            "failure_counts":fail,"joint_failures":pair}


# Research only: these names match the original evaluator's nine checks.
TECHNICAL_GATES = frozenset(("gap2to4","first5m_direction","close_end_wick20pct",
    "first5m_volume10pct","vwap","market_and_sector","breakout_retest"))
REQUIRED_GATES = TECHNICAL_GATES | {"daytrade_qualification","private_license_acknowledged"}

def gate_removal_bounds(n, failure_counts, omit=()):
    """Bounds on all-pass observations if named technical checks are ignored.

    Diagnostic thought experiment, NOT a threshold proposal or signal engine.
    Counts must refer to the SAME population of fully evaluated observations.
    Missing marginals are unknown (0..n), never silently counted as passing.
    No joint distribution, prices, historical returns, API or orders are used.
    Safety checks may not be omitted. Bounds are not expected signal counts.
    """
    if type(n) is not int or n < 0 or not isinstance(failure_counts,dict):
        raise ValueError("invalid population")
    if any(k not in REQUIRED_GATES or type(v) is not int or not 0<=v<=n
           for k,v in failure_counts.items()):
        raise ValueError("invalid failure counts")
    omitted=frozenset(omit)
    if not omitted <= TECHNICAL_GATES:
        raise ValueError("mandatory checks cannot be omitted")
    remaining=REQUIRED_GATES-omitted
    known=[failure_counts[k] for k in remaining if k in failure_counts]
    unknown=remaining-failure_counts.keys()
    lower=0 if unknown else max(0,n-sum(known))
    upper=n-max(known,default=0)
    return {"observations":n,"lower":lower,"upper":upper,
            "unknown_checks":sorted(unknown)}

if __name__ == "__main__":
    import json
    # Purely artificial fixture; no real stock recommendation or data.
    rows = [{"symbol":str(1000+i),"date":"2026-11-30",
             "change":3 if i%2 else -3,"volume":10000-i}
            for i in range(20)]
    print(json.dumps(compare(pool(rows,date(2026,12,1)),6),indent=2))

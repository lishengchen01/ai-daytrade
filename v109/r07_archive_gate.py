"""R07: licensed historical input admission and chronological blind replay.

A retail rolling minute-history endpoint is not a 60-trading-day archive.
Never query it for this experiment. Only explicitly authorized local,
Fugle-schema archives may enter the existing dense-grid replay. No network,
scanner, credentials, orders, raw exports or production writes.
"""
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path
import argparse
import hashlib
import json

from v109 import r06_validation as r06
from v109.r05_out_of_sample import digest
from v109.r06_gap_audit import TW, EXCLUDED_DATES
from v109.attack_defense_replay import Rules, validate_rules
from v109.continuation_capital_r04 import Capital, validate_capital

POLICY = "R07/licensed-archive-independent-holdout-v1"
SAFE = {**r06.SAFE, "policy": POLICY, "raw_saved": False,
        "archive_provenance_independently_verified": False}
MIN_DAYS = 60
MAX_MANIFEST_BYTES = 2_000_000

def horizon(asof):
    """Conservative 30 calendar-day retail window; weekdays are only an upper bound."""
    floor = asof - timedelta(days=30)
    usable = sum(d.weekday() < 5 and d not in EXCLUDED_DATES
                 for d in (floor+timedelta(days=i) for i in range(30)))
    return {**SAFE, "status": "BLOCKED_RETAIL_HISTORY_HORIZON",
            "asof": asof.isoformat(), "retail_calendar_days": 30,
            "retail_weekday_upper_bound_excluding_pilots": usable,
            "required_distinct_trading_days": MIN_DAYS,
            "strategy_evaluated": False, "requests_attempted": 0}

def _read(path):
    p = Path(path)
    if p.is_symlink() or p.stat().st_size > MAX_MANIFEST_BYTES:
        raise ValueError("unsafe input")
    return p.read_bytes()

def _day(value):
    day = date.fromisoformat(value)
    if day.isoformat() != value:
        raise ValueError("invalid date")
    return day

def freeze(manifest, provenance, r, c, holdout, final_days, asof):
    validate_rules(r); validate_capital(c)
    if r.entry_bps <= 0 or r.exit_bps <= 0:
        raise ValueError("positive all-in cost inputs required")
    # This document is predeclared by owner based on trading calendar, license,
    # and pre-session eligibility evidence. Attestation is NOT certification.
    raw = _read(provenance); source = json.loads(raw)
    required = {"source_kind", "license_reference", "calendar_reference",
                "eligibility_reference", "cost_reference", "from", "to",
                "trading_dates", "authorized_personal_backtest",
                "calendar_complete_attested", "universe_complete_attested",
                "raw_price_storage_allowed", "costs_confirmed"}
    if not isinstance(source, dict) or set(source) != required:
        raise ValueError("provenance schema")
    if source["source_kind"] != "AUTHORIZED_LOCAL_FUGLE_SCHEMA_ARCHIVE":
        raise ValueError("long archive required")
    for field in ("license_reference","calendar_reference","eligibility_reference","cost_reference"):
        if not isinstance(source[field], str) or not 1 <= len(source[field].strip()) <= 300:
            raise ValueError("missing source reference")
    for field in ("authorized_personal_backtest","calendar_complete_attested",
                  "universe_complete_attested","raw_price_storage_allowed","costs_confirmed"):
        if source[field] is not True:
            raise ValueError("explicit attestation required")
    start, end = _day(source["from"]), _day(source["to"])
    if start>end or end>=asof or not isinstance(source["trading_dates"],list):
        raise ValueError("archive date range")
    dates = [_day(d) for d in source["trading_dates"]]
    if (dates != sorted(set(dates)) or len(dates)<MIN_DAYS
            or any(d.weekday()>=5 or d<start or d>end or d in EXCLUDED_DATES for d in dates)):
        raise ValueError("calendar admission")
    original = _read(manifest)
    plan, expected, groups, counts = r06.freeze(manifest,r,c,holdout,final_days)
    if _read(manifest)!=original or _read(provenance)!=raw:
        raise ValueError("changed inputs")
    if sorted({d for _,d in expected}) != dates:
        raise ValueError("manifest not equal to predeclared trading calendar")
    # No in-sample ranking, today's symbols, or dropping an entire bad date.
    # Existing per-stock eligibility is checked as of each session.
    samples = [sum(d in g for _,d in expected) for g in groups]
    implementation = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    frozen = digest({"policy": POLICY,"r06":plan,"provenance_sha256":hashlib.sha256(raw).hexdigest(),
                     "implementation":implementation})
    return frozen, plan, expected, groups, counts, samples

def run_stage(stage, manifest, provenance, r, c, holdout, final_days, asof,
              *, confirmed=False, plan_sha=None, directory=None, evidence=None, prior=None):
    frozen, nested, expected, groups, counts, samples = freeze(
        manifest,provenance,r,c,holdout,final_days,asof)
    base = {**SAFE,"plan_sha256":frozen,"split_days":counts,"split_stock_days":samples,
            "strategy_evaluated":False,"requests_attempted":0}
    if stage == "freeze":
        return {**base,"status":"PLAN_FROZEN_NOT_RUN"}
    if not confirmed or plan_sha != frozen or not directory:
        raise ValueError("authorized frozen plan required")
    previous = None
    if stage == "final":
        if (not isinstance(prior,dict) or prior.get("policy")!=POLICY
                or prior.get("plan_sha256")!=frozen or prior.get("status")!="SCREEN_PASS"
                or prior.get("strategy_evaluated") is not True
                or prior.get("deploy_allowed") is not False):
            raise ValueError("R07 screen receipt required")
        previous = {**prior,"policy":r06.SAFE["policy"],"plan_sha256":nested}
    result = r06.evaluate_stage(stage,nested,expected,groups,directory,r,c,previous,evidence)
    return {**result,**base,"status":result["status"],
            "strategy_evaluated":all("normal" in b for b in result["blocks"].values())}

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("stage",choices=("diagnose","freeze","screen","final"))
    p.add_argument("--manifest");p.add_argument("--provenance");p.add_argument("--data-dir")
    p.add_argument("--evidence-dir");p.add_argument("--plan-sha256");p.add_argument("--prior-screen")
    p.add_argument("--confirm-authorized-point-in-time",action="store_true")
    for k in ("stop-fraction","atr-cap","min-net-rr","entry-bps","exit-bps","capital","gross-cap","trade-risk"):
        p.add_argument("--"+k,type=float)
    for k in ("lookback","max-hold","positions","holdout","final-days"):
        p.add_argument("--"+k,type=int)
    a=p.parse_args(argv)
    today=datetime.now(TW).date()
    try:
        if a.stage=="diagnose":
            out=horizon(today)
        elif a.manifest and a.provenance:
            r=Rules(a.stop_fraction,a.atr_cap,a.lookback,a.min_net_rr,a.max_hold,a.entry_bps,a.exit_bps)
            c=Capital(a.capital,a.gross_cap,a.trade_risk,a.positions)
            prior=json.loads(_read(a.prior_screen)) if a.stage=="final" else None
            out=run_stage(a.stage,a.manifest,a.provenance,r,c,a.holdout,a.final_days,today,
                          confirmed=a.confirm_authorized_point_in_time,plan_sha=a.plan_sha256,
                          directory=a.data_dir,evidence=a.evidence_dir,prior=prior)
        else:
            out={**horizon(today),"status":"BLOCKED_AUTHORIZED_ARCHIVE_AND_COST_INPUT_REQUIRED"}
        print(json.dumps(out,allow_nan=False))
        return 2 if out["status"].startswith("BLOCKED") else 0
    except (OSError,ValueError,TypeError,AttributeError,KeyError,OverflowError):
        print(json.dumps({**SAFE,"status":"BLOCKED_PLAN_OR_PROVENANCE","strategy_evaluated":False,
                          "requests_attempted":0}))
        return 2

if __name__=="__main__":raise SystemExit(main())

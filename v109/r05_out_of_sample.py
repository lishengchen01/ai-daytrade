"""R05 fixed chronological holdout gate using authorized local data only.
Freeze manifest + parameters + implementation before opening price files.
Final segment is not loaded during the screening stage. Local attestations
and hashes do not prove provenance or prevent deliberate repeated peeking.
No network, production changes, orders, or push.
"""
from dataclasses import asdict
from pathlib import Path
from collections import Counter
import argparse
import hashlib
import json
from v109.attack_defense_replay import Rules, validate_rules, _paired_lower
from v109.point_in_time_regime import read_manifest, parse_fugle_day
from v109.continuation_capital_r04 import Capital, validate_capital, evaluate, CONTROL, CANDIDATE

PILOT = "2026-12-18"
POLICY = "R05/frozen-R04-confirm-trail-v1"
SOURCES = ("attack_defense_replay.py", "point_in_time_regime.py", "continuation_capital_r04.py",
           "cost_regime_replay.py", "r05_out_of_sample.py")
SAFE = {"deploy_allowed": False, "push_allowed": False, "place_order": False,
        "source": "authorized_local_unverified", "provenance_independently_verified": False}


def digest(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, allow_nan=False,
                                    separators=(",", ":")).encode()).hexdigest()


def freeze(manifest, r, c, holdout, final_days):
    validate_rules(r); validate_capital(c)
    raw = Path(manifest).read_bytes()
    expected = read_manifest(manifest)
    if raw != Path(manifest).read_bytes():
        raise ValueError("manifest changed")
    dates = sorted({e.day for e in expected.values()})
    if (PILOT in [d.isoformat() for d in dates] or type(holdout) is not int
            or type(final_days) is not int or min(holdout,final_days,len(dates)-holdout-final_days)<20):
        raise ValueError("insufficient or overlapping sample")
    groups = (dates[:-holdout-final_days],dates[-holdout-final_days:-final_days],dates[-final_days:])
    src = Path(__file__).resolve().parent
    plan = {"policy": POLICY, "candidate": CANDIDATE, "control": CONTROL,
            "manifest_sha256": hashlib.sha256(raw).hexdigest(),
            "rules": asdict(r), "capital": asdict(c), "split_days": [len(g) for g in groups],
            "implementation": {x: hashlib.sha256((src/x).read_bytes()).hexdigest() for x in SOURCES}}
    return digest(plan), expected, groups, plan["split_days"]


def load_block(expected, dates, directory):
    subset = {k:e for k,e in expected.items() if k[1] in dates}
    root = Path(directory).resolve()
    observed=[]; reasons=Counter()
    for (symbol, day), e in sorted(subset.items()):
        p=root/(symbol+"_"+day.isoformat()+".json")
        try:
            if p.is_symlink() or p.resolve().parent!=root or p.stat().st_size>2_000_000:
                raise ValueError("path or size")
            with p.open(encoding="utf-8-sig") as f:
                observed.append(parse_fugle_day(json.load(f),e))
        except FileNotFoundError:
            reasons["missing_file"]+=1
        except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError):
            reasons["invalid_or_incomplete"]+=1
    return observed, {"expected":len(subset), "usable":len(observed),
                      "exclusions":dict(reasons), "complete":len(observed)==len(subset)}


def block(days, dates, r, c):
    m={}; stress={}; daily={}
    for mode in (CONTROL,CANDIDATE):
        m[mode],daily[mode]=evaluate(days,r,c,mode)
        stress[mode],_=evaluate(days,r,c,mode,2.)
    a,b=m[CONTROL],m[CANDIDATE]
    sa,sb=stress[CONTROL],stress[CANDIDATE]
    lower=_paired_lower([daily[CANDIDATE][d]-daily[CONTROL][d] for d in dates])
    checks={"minimum_trade_count":min(a["trades"],b["trades"])>=100,
            "beats_cash_and_control":b["net_pnl"]>max(0,a["net_pnl"]),
            "drawdown":b["realized_drawdown"]<=a["realized_drawdown"],
            "paired_lower":lower is not None and lower>0,
            "double_cost":min(sa["trades"],sb["trades"])>=100 and sb["net_pnl"]>max(0,sa["net_pnl"])
                          and sb["realized_drawdown"]<=sa["realized_drawdown"]}
    return {"normal":m,"double_cost":stress,"paired_lower":lower,"checks":checks,"pass":all(checks.values())}


def evaluate_stage(stage, plan_id, expected, groups, directory, r, c, prior=None):
    result={**SAFE,"plan_sha256":plan_id, "stage":stage, "blocks":{}, "status":"NO_PROMOTION"}
    if stage=="screen":
        selected=zip(("discovery","holdout"),groups[:2])
    elif stage=="final":
        if (not isinstance(prior,dict) or prior.get("plan_sha256")!=plan_id
                or prior.get("stage")!="screen" or prior.get("status")!="SCREEN_PASS"
                or prior.get("deploy_allowed") is not False
                or set(prior.get("blocks",{}))!={"discovery","holdout"}
                or not all(b.get("pass") is True for b in prior["blocks"].values())):
            raise ValueError("prior screen pass required")
        selected=[("final",groups[2])]
    else:
        raise ValueError("stage")
    for name, dates in selected:
        days, q=load_block(expected,set(dates),directory)
        if not q["complete"] or not days:
            result["blocks"][name]={"coverage":q,"pass":False}
            result["status"]="BLOCKED_COVERAGE"
            return result
        result["blocks"][name]={**block(days,dates,r,c),"coverage":q}
        del days
    if all(b["pass"] for b in result["blocks"].values()):
        result["status"]="SCREEN_PASS" if stage=="screen" else "INDEPENDENT_REVIEW_REQUIRED"
    return result


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("stage",choices=("freeze","screen","final"))
    p.add_argument("--manifest",required=True)
    p.add_argument("--data-dir")
    p.add_argument("--plan-sha256")
    p.add_argument("--prior-screen")
    p.add_argument("--confirm-authorized-point-in-time",action="store_true")
    for k in ("stop-fraction","atr-cap","min-net-rr","entry-bps","exit-bps","capital","gross-cap","trade-risk"):
        p.add_argument("--"+k,type=float,required=True)
    for k in ("lookback","max-hold","positions","holdout","final-days"):
        p.add_argument("--"+k,type=int,required=True)
    a=p.parse_args()
    try:
        r=Rules(a.stop_fraction,a.atr_cap,a.lookback,a.min_net_rr,a.max_hold,a.entry_bps,a.exit_bps)
        c=Capital(a.capital,a.gross_cap,a.trade_risk,a.positions)
        plan,expected,groups,counts=freeze(a.manifest,r,c,a.holdout,a.final_days)
        if a.stage=="freeze":
            out={**SAFE,"status":"PLAN_FROZEN_NOT_RUN","plan_sha256":plan,"split_days":counts}
        else:
            if not a.confirm_authorized_point_in_time or a.plan_sha256!=plan or not a.data_dir:
                raise ValueError("explicit authorization and pre-registered plan required")
            prior=None
            if a.stage=="final":
                with Path(a.prior_screen).open(encoding="utf-8") as f:
                    prior=json.load(f)
            out=evaluate_stage(a.stage,plan,expected,groups,a.data_dir,r,c,prior)
        print(json.dumps(out,allow_nan=False))
        return 2 if out["status"].startswith("BLOCKED") else 0
    except (OSError,ValueError,TypeError,KeyError,AttributeError,OverflowError):
        print(json.dumps({**SAFE,"status":"BLOCKED_PLAN_OR_AUTHORIZATION"}))
        return 2

if __name__=="__main__":
    raise SystemExit(main())

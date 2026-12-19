"""Fixed R05 candidate, R06 missing-aware admission and independent holdout.
No sparse-session fill, no survivor-only performance; final not opened before
screen passes. Inputs must be separately authorized and predeclared; hashes
and attestations are not independent verification or a deployment decision.
"""
from collections import Counter
from pathlib import Path
import argparse
import hashlib
import json
from v109 import r05_out_of_sample as previous
from v109.r06_gap_audit import audit,EXCLUDED_DATES,N
from v109.point_in_time_regime import parse_fugle_day
from v109.attack_defense_replay import Rules
from v109.continuation_capital_r04 import Capital

SAFE={**previous.SAFE,"policy":"R06/missing-aware-frozen-R04-v1",
      "dense_only":True,"no_fill":True}

def freeze(manifest,r,c,holdout,final_days):
    old,expected,groups,counts=previous.freeze(manifest,r,c,holdout,final_days)
    if EXCLUDED_DATES.intersection(d for _,d in expected):
        raise ValueError("quality pilot dates may not enter performance sample")
    root=Path(__file__).resolve().parent
    fingerprint={name:hashlib.sha256((root/name).read_bytes()).hexdigest()
                 for name in ("r06_gap_audit.py","r06_validation.py")}
    return previous.digest({"policy":SAFE["policy"],"r05_plan":old,"implementation":fingerprint,
                            "excluded_dates":sorted(d.isoformat() for d in EXCLUDED_DATES)}),expected,groups,counts


def _read(root,name):
    p=root/name
    if p.is_symlink() or p.resolve().parent!=root or p.stat().st_size>2_000_000:
        raise ValueError("unsafe input")
    with p.open(encoding="utf-8-sig") as f:
        return json.load(f)


def load_block(expected,dates,directory,evidence_directory=None):
    """Only load dates in current block, including any evidence files.
    For an absent file don't pretend there were N missing trades.
    """
    wanted={k:e for k,e in expected.items() if k[1] in dates}
    root=Path(directory).resolve()
    eroot=Path(evidence_directory).resolve() if evidence_directory else None
    observed=[];reasons=Counter();gaps=Counter();coverage=Counter()
    for (symbol,day),e in sorted(wanted.items()):
        name=symbol+"_"+day.isoformat()+".json"
        try:
            payload=_read(root,name)
        except FileNotFoundError:
            reasons["missing_file"]+=1;continue
        except (OSError,ValueError,TypeError):
            reasons["unreadable_file"]+=1;continue
        evidence=None
        if eroot:
            try:evidence=_read(eroot,name)
            except FileNotFoundError:pass
            except (OSError,ValueError,TypeError):
                reasons["unreadable_evidence"]+=1;continue
        q=audit(payload,symbol,day,e.exchange,evidence)
        reasons[q["status"]]+=1
        if q["observed"] is not None and not q.get("invalid"):
            coverage["auditable_minutes"]+=N
            coverage["observed_minutes"]+=q["observed"]
            coverage["absent_minutes"]+=q["missing"]
            gaps.update(q["gap_reasons"])
        if q["dense_eligible"]:
            try:observed.append(parse_fugle_day(payload,e))
            except (ValueError,TypeError,KeyError,AttributeError,OverflowError):
                reasons["dense_adapter_disagreed"]+=1
    q={"expected":len(wanted),"usable":len(observed),
       "complete":bool(wanted) and len(observed)==len(wanted),
       "expected_minutes":len(wanted)*N,
       "auditable_minutes":coverage["auditable_minutes"],
       "observed_minutes":coverage["observed_minutes"],"absent_minutes":coverage["absent_minutes"],
       "unclassified_minutes":len(wanted)*N-coverage["auditable_minutes"],
       "quality_statuses":dict(reasons),"gap_reasons":dict(gaps)}
    return observed,q


def evaluate_stage(stage,plan_id,expected,groups,directory,r,c,prior=None,evidence_directory=None):
    result={**SAFE,"plan_sha256":plan_id,"stage":stage,"blocks":{},"status":"NO_PROMOTION"}
    if stage=="screen":
        selected=list(zip(("discovery","holdout"),groups[:2]))
    elif stage=="final":
        if (not isinstance(prior,dict) or prior.get("plan_sha256")!=plan_id
            or prior.get("policy")!=SAFE["policy"] or prior.get("stage")!="screen"
            or prior.get("status")!="SCREEN_PASS" or prior.get("deploy_allowed") is not False
            or set(prior.get("blocks",{}))!={"discovery","holdout"}
            or not all(b.get("pass") is True and b.get("coverage",{}).get("complete") is True
                       for b in prior["blocks"].values())):
            raise ValueError("previous screen pass required")
        selected=[("final",groups[2])]
    else:raise ValueError("stage")
    # Admission is global across this stage: no performance until *all*
    # stage blocks are quality-complete. Final remains unopened at screen.
    datasets=[]
    for name,dates in selected:
        days,q=load_block(expected,set(dates),directory,evidence_directory)
        result["blocks"][name]={"coverage":q,"pass":False}
        datasets.append((name,dates,days))
    if any(not b["coverage"]["complete"] for b in result["blocks"].values()):
        result["status"]="BLOCKED_COVERAGE"
        return result
    for name,dates,days in datasets:
        result["blocks"][name].update(previous.block(days,dates,r,c))
    if all(b["pass"] for b in result["blocks"].values()):
        result["status"]="SCREEN_PASS" if stage=="screen" else "INDEPENDENT_REVIEW_REQUIRED"
    return result


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("stage",choices=("freeze","screen","final"))
    p.add_argument("--manifest",required=True)
    p.add_argument("--data-dir");p.add_argument("--evidence-dir")
    p.add_argument("--plan-sha256");p.add_argument("--prior-screen")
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
                raise ValueError("explicit permission and pre-registered plan")
            prior=None
            if a.stage=="final":
                with Path(a.prior_screen).open(encoding="utf-8") as f:prior=json.load(f)
            out=evaluate_stage(a.stage,plan,expected,groups,a.data_dir,r,c,prior,a.evidence_dir)
        print(json.dumps(out,allow_nan=False))
        return 2 if out["status"].startswith("BLOCKED") else 0
    except (OSError,ValueError,TypeError,AttributeError,KeyError,OverflowError):
        print(json.dumps({**SAFE,"status":"BLOCKED_PLAN_OR_AUTHORIZATION"}))
        return 2

if __name__=="__main__":raise SystemExit(main())

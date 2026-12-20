"""R08 research: locked factorial contrasts and out-of-time path diagnostics.
No synthetic performance run, API, raw exports, order, push or deployment.
The 10-bar outcome is evaluation-only and never enters trading decisions.
"""
from collections import Counter, defaultdict
from pathlib import Path
from datetime import datetime
from statistics import median
import argparse
import hashlib
import json

from v109 import continuation_capital_r04 as replay
from v109 import r07_archive_gate as r07
from v109 import r06_validation as r06
from v109.attack_defense_replay import Rules, _paired_lower, validate_session
from v109.r05_out_of_sample import digest

POLICY="R08/frozen-factorial-breakout-path-v1"
SAFE={**r07.SAFE,"policy":POLICY,"control_is_production":False,
      "future_outcome_is_trade_input":False,"auto_strategy_selection":False}
CANDIDATE=replay.CANDIDATE
CONTROL=replay.CONTROL
MATCHED="confirm_fixed"
HORIZON=10
MIN_TRADES=100
# Directional contrasts, not a ranking or automatic strategy selection.
CONTRASTS=(("delay_effect","immediate_fixed","delay_fixed"),
           ("confirmation_effect","delay_fixed","confirm_fixed"),
           ("structure_effect","confirm_fixed","confirm_structure"),
           ("trail_effect","confirm_structure","confirm_trail"),
           ("scale_vs_trail","confirm_trail","confirm_scale"),
           ("dynamic_vs_fixed","confirm_fixed","confirm_trail"),
           ("whole_candidate","immediate_fixed","confirm_trail"))

def early_state(prefix,t):
    """Only the two completed confirmation bars: retest and volume are diagnostics."""
    state=replay.confirmation(prefix,t)
    a,b=prefix[t.i:]
    touched=(min(a.low,b.low)<=t.edge if t.side==1 else max(a.high,b.high)>=t.edge)
    label=("retest_hold" if touched else "unretested_hold") if state=="continuation" else state
    prior=median(x.volume for x in prefix[t.i-21:t.i-1])
    volume="held" if (a.volume+b.volume)/2>=prior else "faded"
    return label,volume

def future_state(future,t,decision_close):
    """Evaluation label only, fixed next ten completed bars relative to same edge."""
    if len(future)!=HORIZON:
        raise ValueError("fixed future horizon required")
    d=t.side
    if any(d*(b.close-t.edge)<=0 for b in future):
        return "edge_failure"
    if d*(future[-1].close-decision_close)>0:
        return "continued"
    return "stagnant"

def breakout_diagnostics(days):
    """Compare all predeclared, eligible trigger slots, not just filled/winning trades.
    Report aggregate confusion by side & volume. Repeated stock-day slots
    are correlated. They are descriptive opportunities, not independent trials.
    """
    counts=Counter();table=defaultdict(Counter);side_table=defaultdict(Counter);volume_table=defaultdict(Counter)
    for item in days:
        validate_session(item.session)
        bars=item.session.bars;e=item.eligibility
        for i in replay.SLOTS:
            counts["slots"]+=1
            t=replay.trigger(bars[:i],i)
            if t is None:
                counts["no_breakout"]+=1;continue
            if not (e.long_allowed if t.side==1 else e.short_allowed):
                counts["direction_ineligible"]+=1;continue
            j=i+replay.DELAY
            if j+HORIZON>len(bars):
                counts["insufficient_horizon"]+=1;continue
            label,vol=early_state(bars[:j],t)
            outcome=future_state(bars[j:j+HORIZON],t,bars[j-1].close)
            table[label][outcome]+=1
            side_table[("long" if t.side==1 else "short")+"/"+label][outcome]+=1
            volume_table[vol+"/"+label][outcome]+=1
            counts["labeled"]+=1
    if sum(sum(x.values()) for x in table.values())!=counts["labeled"]:
        raise AssertionError("diagnostic count mismatch")
    if sum(counts[k] for k in ("no_breakout","direction_ineligible","insufficient_horizon","labeled"))!=counts["slots"]:
        raise AssertionError("slot count mismatch")
    # Do not calculate a rate from an empty category or aggregate away the denominator.
    def rows(t):
        result={}
        for label,d in sorted(t.items()):
            n=sum(d.values())
            result[label]={"n":n,"edge_failure":d["edge_failure"],"continued":d["continued"],
                           "stagnant":d["stagnant"],"edge_failure_rate":d["edge_failure"]/n,
                           "continuation_rate":d["continued"]/n}
        return result
    return {"horizon_completed_bars":HORIZON,"counts":dict(counts),
            "early_vs_later":rows(table),"by_side":rows(side_table),
            "by_volume":rows(volume_table),"causal_inference":False}

def _contrast(a,b,da,db,dates):
    """Matched calendar and common opportunity denominator, regardless of trade count."""
    if set(da)!=set(dates) or set(db)!=set(dates) or a["counts"]["slots"]!=b["counts"]["slots"]:
        raise ValueError("unmatched exposure calendar or slots")
    slots=a["counts"]["slots"]
    return {"net_delta":b["net_pnl"]-a["net_pnl"],
            "net_delta_per_slot":(b["net_pnl"]-a["net_pnl"])/slots if slots else None,
            "paired_daily_lower":_paired_lower([db[d]-da[d] for d in dates]),
            "trade_count_delta":b["trades"]-a["trades"],
            "drawdown_delta":b["realized_drawdown"]-a["realized_drawdown"]}

def block(days,dates,r,c):
    dates=tuple(dates)
    if sorted(set(dates))!=list(dates) or len(dates)<20:
        raise ValueError("independent trading-date block required")
    metrics={};contrasts={}
    for stress in (1.,2.):
        m={};daily={}
        for mode in replay.MODES:
            m[mode],daily[mode]=replay.evaluate(days,r,c,mode,stress)
            if set(daily[mode])!=set(dates):
                raise ValueError("strategy replay calendar mismatch")
        key="normal" if stress==1 else "double_cost"
        metrics[key]=m
        contrasts[key]={name:_contrast(m[a],m[b],daily[a],daily[b],dates)
                        for name,a,b in CONTRASTS}
    # Frozen candidate must beat both the immediate AND same-confirmation
    # fixed plan after costs (matched comparison avoids crediting dynamics
    # for simply trading fewer/different breakouts). Others descriptive.
    checks={}
    for key,m in metrics.items():
        candidate=m[CANDIDATE]
        checks[key+"_sample"]=min(m[x]["trades"] for x in (CONTROL,MATCHED,CANDIDATE))>=MIN_TRADES
        checks[key+"_beats_cash"]=candidate["net_pnl"]>0
        for label,comparison in (("immediate",CONTROL),("matched_fixed",MATCHED)):
            name="whole_candidate" if comparison==CONTROL else "dynamic_vs_fixed"
            contrast=contrasts[key][name];lower=contrast["paired_daily_lower"]
            checks[key+"_beats_"+label]=contrast["net_delta"]>0
            checks[key+"_drawdown_"+label]=contrast["drawdown_delta"]<=0
            checks[key+"_paired_lower_"+label]=lower is not None and lower>0
    return {**metrics,"contrasts":contrasts,"breakout_diagnostics":breakout_diagnostics(days),
            "co_primary_checks":checks,"pass":all(checks.values())}

def freeze(manifest,provenance,r,c,holdout,final_days,asof):
    parent,_,expected,groups,counts,samples=r07.freeze(
        manifest,provenance,r,c,holdout,final_days,asof)
    fingerprint=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    return digest({"policy":POLICY,"r07_plan":parent,"implementation":fingerprint,
                   "contrasts":CONTRASTS,"candidate":CANDIDATE,"matched":MATCHED,
                   "label_horizon":HORIZON,"min_trades":MIN_TRADES}),expected,groups,counts,samples

def run_stage(stage,manifest,provenance,r,c,holdout,final_days,asof,
              *,confirmed=False,plan_sha=None,directory=None,evidence=None,prior=None):
    frozen,expected,groups,counts,samples=freeze(manifest,provenance,r,c,holdout,final_days,asof)
    result={**SAFE,"plan_sha256":frozen,"split_days":counts,"split_stock_days":samples,
            "stage":stage,"blocks":{},"strategy_evaluated":False,"requests_attempted":0}
    if stage=="freeze":
        return {**result,"status":"PLAN_FROZEN_NOT_RUN"}
    if not confirmed or plan_sha!=frozen or not directory:
        raise ValueError("authorized frozen plan required")
    if stage=="screen":
        selected=list(zip(("discovery","holdout"),groups[:2]))
    elif stage=="final":
        if (not isinstance(prior,dict) or prior.get("policy")!=POLICY
            or prior.get("plan_sha256")!=frozen or prior.get("stage")!="screen"
            or prior.get("status")!="SCREEN_PASS" or prior.get("strategy_evaluated") is not True
            or prior.get("deploy_allowed") is not False
            or set(prior.get("blocks",{}))!={"discovery","holdout"}
            or not all(b.get("pass") is True and b.get("coverage",{}).get("complete") is True
                       for b in prior["blocks"].values())):
            raise ValueError("R08 screen receipt required")
        selected=[("final",groups[2])]
    else:
        raise ValueError("stage")
    datasets=[]
    for name,dates in selected:
        dataset,coverage=r06.load_block(expected,set(dates),directory,evidence)
        result["blocks"][name]={"coverage":coverage,"pass":False}
        datasets.append((name,dates,dataset))
    if any(not b["coverage"]["complete"] for b in result["blocks"].values()):
        return {**result,"status":"BLOCKED_COVERAGE"}
    for name,dates,dataset in datasets:
        result["blocks"][name].update(block(dataset,dates,r,c))
    result["strategy_evaluated"]=True
    status="NO_PROMOTION"
    if all(b["pass"] for b in result["blocks"].values()):
        status="SCREEN_PASS" if stage=="screen" else "INDEPENDENT_REVIEW_REQUIRED"
    return {**result,"status":status}

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("stage",choices=("freeze","screen","final"))
    p.add_argument("--manifest");p.add_argument("--provenance");p.add_argument("--data-dir")
    p.add_argument("--evidence-dir");p.add_argument("--plan-sha256");p.add_argument("--prior-screen")
    p.add_argument("--confirm-authorized-point-in-time",action="store_true")
    for k in ("stop-fraction","atr-cap","min-net-rr","entry-bps","exit-bps","capital","gross-cap","trade-risk"):
        p.add_argument("--"+k,type=float)
    for k in ("lookback","max-hold","positions","holdout","final-days"):
        p.add_argument("--"+k,type=int)
    a=p.parse_args(argv)
    try:
        if not a.manifest or not a.provenance:
            out={**SAFE,"status":"BLOCKED_AUTHORIZED_ARCHIVE_AND_COST_INPUT_REQUIRED",
                 "strategy_evaluated":False,"requests_attempted":0}
        else:
            r=Rules(a.stop_fraction,a.atr_cap,a.lookback,a.min_net_rr,a.max_hold,a.entry_bps,a.exit_bps)
            c=replay.Capital(a.capital,a.gross_cap,a.trade_risk,a.positions)
            prior=json.loads(r07._read(a.prior_screen)) if a.stage=="final" else None
            out=run_stage(a.stage,a.manifest,a.provenance,r,c,a.holdout,a.final_days,
                datetime.now(r07.TW).date(),confirmed=a.confirm_authorized_point_in_time,
                plan_sha=a.plan_sha256,directory=a.data_dir,evidence=a.evidence_dir,prior=prior)
        print(json.dumps(out,allow_nan=False))
        return 2 if out["status"].startswith("BLOCKED") else 0
    except (OSError,ValueError,TypeError,AttributeError,KeyError,OverflowError):
        print(json.dumps({**SAFE,"status":"BLOCKED_PLAN_OR_PROVENANCE",
                          "strategy_evaluated":False,"requests_attempted":0}))
        return 2

if __name__=="__main__":raise SystemExit(main())

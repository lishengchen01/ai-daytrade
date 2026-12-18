"""R03: strictly local historical-data admission + point-in-time routing.
No API calls/credentials, orders, notifications, or public data writes.
Research signal generation is NOT a reproduction of the deployed scanner.
"""
from __future__ import annotations
from collections import Counter, defaultdict
from datetime import date, datetime, time, timedelta
from pathlib import Path
from statistics import mean
from dataclasses import dataclass
import argparse
import csv
import json
import re

from v109.attack_defense_replay import (
    Bar, Signal, Session, Rules, TW, START, N_BARS, validate_rules,
    validate_session, _timestamp, _paired_lower, finite,
)
from v109.cost_regime_replay import evaluate

ROUTES=("momentum_control","trend_only","range_only","regime_router")
POLICY="fixed_chase"  # all routes same frozen exit/cost logic
EXPECTED_HEADER={"symbol","date","exchange","instrument","known_at","long_allowed","short_allowed"}
MINUTE_RE=re.compile(r"^[1-9][0-9]{3}$")

@dataclass(frozen=True)
class Eligibility:
    symbol: str
    day: date
    exchange: str
    known_at: datetime
    long_allowed: bool
    short_allowed: bool

@dataclass(frozen=True)
class InputDay:
    eligibility: Eligibility
    session: Session


def read_manifest(path):
    """User-predeclared historical population; not current eligible list.
    Reject missing point-in-time eligibility rather than inferring it.
    """
    out={}
    with Path(path).open(encoding="utf-8-sig",newline="") as f:
        rows=csv.DictReader(f)
        if set(rows.fieldnames or ())!=EXPECTED_HEADER:raise ValueError("manifest schema")
        for raw in rows:
            code=raw["symbol"];day=date.fromisoformat(raw["date"])
            known=_timestamp(raw["known_at"])
            if (not MINUTE_RE.fullmatch(code) or raw["exchange"] not in ("TWSE","TPEx")
                or raw["instrument"]!="EQUITY" or day.weekday()>=5
                or day>=datetime.now(TW).date()
                or known>datetime.combine(day,time(9),TW)
                or raw["long_allowed"] not in ("0","1") or raw["short_allowed"] not in ("0","1")):
                raise ValueError("manifest provenance or eligibility")
            k=(code,day)
            if k in out:raise ValueError("duplicate expected session")
            out[k]=Eligibility(code,day,raw["exchange"],known,
                               raw["long_allowed"]=="1",raw["short_allowed"]=="1")
    if not out:raise ValueError("empty manifest")
    return out


def parse_fugle_day(payload,e):
    """Accept a single symbol's authorized historical single-day 1m response.
    Strictly validate the 09:00–13:19 continuous research window. A missing
    bar may mean no trades; do not fabricate one or call it bad provider data.
    """
    if (not isinstance(payload,dict) or payload.get("sample") or payload.get("symbol")!=e.symbol
        or payload.get("exchange") not in {e.exchange,e.exchange.upper()}
        or payload.get("type") not in (None,"EQUITY") or str(payload.get("timeframe"))!="1"
        or payload.get("sort")!="asc" or payload.get("adjusted") is True
        or not isinstance(payload.get("data"),list)):
        raise ValueError("incompatible provider metadata")
    start=datetime.combine(e.day,START,TW);bars=[];seen=set();prev=None
    for raw in payload["data"]:
        at=_timestamp(raw["date"])
        if at.date()!=e.day:raise ValueError("unexpected date")
        if at in seen or (prev is not None and at<=prev):raise ValueError("duplicate or unordered bar")
        seen.add(at);prev=at
        # Continuous minutes through 13:24 and separate 13:30 close.
        if not (time(9)<=at.time()<time(13,25) or at.time()==time(13,30)):
            raise ValueError("not regular-session bar")
        vals=tuple(raw[k] for k in ("open","high","low","close","volume"))
        if any(not finite(x) for x in vals):
            raise ValueError("non-numeric provider field")
        o,h,l,c,lots=vals
        # Fugle board-lot volume is lots; convert to shares. No inferred
        # no-trade bars or daily-volume equality assumption.
        if not (0<l<=min(o,c)<=max(o,c)<=h and lots>0 and float(lots).is_integer()):
            raise ValueError("invalid provider bar")
        if at<start+timedelta(minutes=N_BARS):
            bars.append(Bar(at,o,h,l,c,lots*1000))
    s=Session(tuple(bars),())
    validate_session(s)
    return InputDay(e,s)


def load_local(manifest_path,directory):
    """Expected path <symbol>_<YYYY-MM-DD>.json, one authorized response/day.
    No network, no source payload returned or serialized. Unknown or absent
    sessions remain explicitly missing; restricted file paths fail closed.
    """
    expected=read_manifest(manifest_path);root=Path(directory).resolve()
    observed=[];reasons=Counter()
    for (symbol,day),e in sorted(expected.items()):
        p=root/(symbol+"_"+day.isoformat()+".json")
        try:
            if p.is_symlink() or p.resolve().parent!=root:raise ValueError("external path")
            with p.open(encoding="utf-8-sig") as f:data=json.load(f)
            observed.append(parse_fugle_day(data,e))
        except FileNotFoundError:reasons["missing_file"]+=1
        except (OSError,ValueError,KeyError,TypeError,OverflowError,AttributeError):
            reasons["unusable_or_incomplete"]+=1
    dates={k[1] for k in expected}
    return observed,{"expected_symbol_days":len(expected),"usable_symbol_days":len(observed),
                     "expected_dates":len(dates),"usable_dates":len({s.eligibility.day for s in observed}),
                     "complete_coverage":len(observed)==len(expected),"exclusions":dict(reasons),
                     "universe_manifest_independently_verified":False}


def regime(prefix):
    """Fixed 20-return efficiency classification only; not causal proof."""
    if len(prefix)<21:return "unknown",0
    close=[b.close for b in prefix[-21:]]
    path=sum(abs(b-a) for a,b in zip(close,close[1:]))
    delta=close[-1]-close[0]
    if path<=0:return "unknown",0
    er=abs(delta)/path
    if er>=.55 and delta:return "trend",1 if delta>0 else -1
    if er<=.25:return "range",0
    return "uncertain",0


def decision(prefix,route):
    # Same calendar of opportunities, no future geometry. Range reversal
    # requires prior close near an already-completed range edge, followed
    # by current completed close moving back inward.
    if route not in ROUTES:raise ValueError("route")
    if len(prefix)<21:return None,"unknown"
    state,d=regime(prefix)
    c=prefix[-1].close;prev=prefix[-2].close
    momentum=c-prefix[-6].close
    if route=="momentum_control":
        return ("LONG" if momentum>0 else "SHORT" if momentum<0 else None),state
    if route in ("trend_only","regime_router") and state=="trend":
        return ("LONG" if d>0 and momentum>0 else "SHORT" if d<0 and momentum<0 else None),state
    if route in ("range_only","regime_router") and state=="range":
        past=prefix[-21:-1];lo=min(b.low for b in past);hi=max(b.high for b in past)
        if hi<=lo:return None,state
        zone=.2*(hi-lo)
        if prev<=lo+zone and c>prev and c<hi:return "LONG",state
        if prev>=hi-zone and c<prev and c>lo:return "SHORT",state
    return None,state


def build_sessions(days,route):
    counts=Counter();sessions=[]
    for item in days:
        s=item.session;e=item.eligibility
        validate_session(s)
        if s.bars[0].at.date()!=e.day:raise ValueError("manifest session mismatch")
        signals=[]
        for i in range(25,250,10):
            prefix=s.bars[:i];side,state=decision(prefix,route)
            counts["slots"]+=1;counts["state_"+state]+=1
            if prefix[-1].close>100:counts["price_excluded"]+=1
            elif side is None:counts["abstain"]+=1
            elif (side=="LONG" and not e.long_allowed) or (side=="SHORT" and not e.short_allowed):
                counts["eligibility_excluded"]+=1
            else:
                signals.append(Signal(s.bars[i].at,side));counts["admitted_"+side.lower()]+=1
        sessions.append(Session(s.bars,tuple(signals)))
    if counts["slots"]!=sum(counts[k] for k in ("price_excluded","abstain","eligibility_excluded",
                                              "admitted_long","admitted_short")):
        raise AssertionError("unreconciled opportunities")
    return sessions,dict(counts)


def report(days,r,*,holdout,final_days,source,coverage):
    validate_rules(r)
    if source not in ("synthetic_fixture","authorized_local_unverified"):raise ValueError("source")
    if not coverage.get("complete_coverage") or not days:
        return {"status":"BLOCKED_INCOMPLETE_COVERAGE","coverage":coverage,"deploy_allowed":False,
                "push_allowed":False,"place_order":False}
    keys=[(x.eligibility.symbol,x.eligibility.day) for x in days]
    if len(set(keys))!=len(keys):raise ValueError("duplicate session")
    dates=sorted({e.eligibility.day for e in days})
    if source!="synthetic_fixture" and dates[-1]>=datetime.now(TW).date():raise ValueError("past only")
    if (type(holdout) is not int or type(final_days) is not int or
            min(holdout,final_days)<1 or holdout+final_days>=len(dates)):raise ValueError("three split")
    split=(dates[:-holdout-final_days],dates[-holdout-final_days:-final_days],dates[-final_days:])
    # Pre-register the complementary router; do not select least loss or
    # modify the routing thresholds using any of the suffix partitions.
    out={"source":source,"status":"FIXTURE_ONLY" if source=="synthetic_fixture" else "NO_PROMOTION",
         "split_days":[len(x) for x in split],"coverage":coverage,"frozen_route":"regime_router",
         "abstain_reference_r":0,"control_is_production":False,"deploy_allowed":False,
         "push_allowed":False,"place_order":False,"portfolio_modeled":False}
    blocks={}
    for label,ds in zip(("discovery","holdout","final"),split):
        selected=[x for x in days if x.eligibility.day in set(ds)];routes={};daily={}
        for route in ROUTES:
            s,c=build_sessions(selected,route)
            m,d=evaluate(s,r,ds,POLICY);sm,sd=evaluate(s,r,ds,POLICY,stress=2)
            routes[route]={"metrics":m,"opportunities":c,"stress":sm,
                           "common_r_per_slot":m["common_r"]/c["slots"] if c["slots"] else None}
            daily[route]=d
        a=routes["momentum_control"];b=routes["regime_router"]
        x,y=a["metrics"],b["metrics"];sx,sy=a["stress"],b["stress"]
        lower=_paired_lower([daily["regime_router"][d]-daily["momentum_control"][d] for d in ds])
        checks={"min_days":len(ds)>=20,"min_trades":min(x["trades"],y["trades"])>=100,
                "positive_vs_abstain":y["common_r"]>max(0,x["common_r"]),
                "paired_lower":lower is not None and lower>0,
                "drawdown_not_worse":y["drawdown_r"]<=x["drawdown_r"],
                "stress":sy["trades"]>=100 and sy["common_r"]>max(0,sx["common_r"])
                         and sy["drawdown_r"]<=sx["drawdown_r"]}
        blocks[label]={"routes":routes,"paired_daily_delta_lower_95_r":lower,
                       "checks":checks,"numeric_screen":all(checks.values())}
    out["blocks"]=blocks;out["numeric_screen_passed"]=all(v["numeric_screen"] for v in blocks.values())
    if source!="synthetic_fixture" and out["numeric_screen_passed"]:
        out["status"]="EVIDENCE_REVIEW_REQUIRED" # no deployment even when screen passes
    return out


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--manifest",required=True);p.add_argument("--historical-json-dir",required=True)
    p.add_argument("--confirm-authorized-point-in-time",action="store_true")
    for k in ("stop-fraction","atr-cap","min-net-rr","entry-bps","exit-bps"):
        p.add_argument("--"+k,type=float,required=True)
    for k in ("lookback","max-hold","holdout","final-days"):p.add_argument("--"+k,type=int,required=True)
    a=p.parse_args()
    try:
        if not a.confirm_authorized_point_in_time:raise ValueError("authorization required")
        r=Rules(a.stop_fraction,a.atr_cap,a.lookback,a.min_net_rr,a.max_hold,a.entry_bps,a.exit_bps)
        ds,q=load_local(a.manifest,a.historical_json_dir)
        out=report(ds,r,holdout=a.holdout,final_days=a.final_days,
                   source="authorized_local_unverified",coverage=q)
        print(json.dumps(out,allow_nan=False))
        return 2 if out["status"]=="BLOCKED_INCOMPLETE_COVERAGE" else 0
    except (OSError,ValueError,TypeError,OverflowError,AttributeError,KeyError):
        print(json.dumps({"status":"BLOCKED_DATA_OR_ASSUMPTIONS","deploy_allowed":False,
                          "push_allowed":False,"place_order":False}))
        return 2
if __name__=="__main__":raise SystemExit(main())

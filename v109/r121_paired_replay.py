"""R12.1: four-way paired context counterfactual, offline and research-only.
Input is an authorized, caller-attested complete point-in-time screen pack.
No network, final sample, order, push, installation or production change.
"""
from collections import Counter, defaultdict
from datetime import date,datetime,timedelta,time
from pathlib import Path
import argparse,json,math,statistics,sys
from v109.r12_context_ablation import SAFETY,CONTEXT,PATHS,MODES
from v109.r12_live_diagnostics import TW

SYMBOLS=("1101","1216","2303","2884")
MONTHS=((9,(1,2,3,4,7,8,9,10,11,14,15,16,17,18,21,22,23,24,29,30)),
        (10,(1,2,5,6,7,8,12,13,14,15,16,19,20,21,22,27,28,29,30)),
        (11,(2,)))
DAYS=tuple(date(2026,m,d) for m,ds in MONTHS for d in ds)
GROUPS=(DAYS[:20],DAYS[20:])
SLOT_OFFSETS=tuple(range(25,230,10))
SCHEMA="R12.1/paired-point-in-time-screen-v1"
STOP=.02
TARGET_R=2.
COST_BPS=35.
HORIZON=29
CAP=100.
MAX_BYTES=64*1024*1024
SAFE={"policy":SCHEMA,"deploy_allowed":False,"raw_saved":False,
      "order_placed":False,"push_sent":False,"scanner_modified":False,
      "final_prices_requested":False,"actual_fill_model":False,
      "actual_account_costs_confirmed":False,"source_independently_verified":False,
      "portfolio_performance_measured":False}
ATTEST=("authorized_personal_research","unadjusted_regular_board_lot",
        "predeclared_full_universe","point_in_time_paths",
        "point_in_time_market_and_sector_membership","point_in_time_eligibility_and_risk")

def plan():
    return {"symbols":list(SYMBOLS),
            "screen_dates":[[d.isoformat() for d in g] for g in GROUPS],
            "opportunities_per_stock_day_per_side":len(SLOT_OFFSETS),
            "screen_event_opportunities":len(SYMBOLS)*len(DAYS)*len(SLOT_OFFSETS)*2,
            "modes":{n:list(flags) for n,flags in MODES.items()},
            "fixed_price_cap":CAP,"stop_fraction":STOP,"target_r":TARGET_R,
            "cost_bps_each_side_scenario":COST_BPS,"stress_multipliers":[1,2],
            "future_minutes":HORIZON,"final_not_opened":True,
            "event_level_not_portfolio":True,
            "required_attestations":list(ATTEST),"input_schema":SCHEMA}

def _stamp(value):
    if not isinstance(value,str):raise ValueError("timestamp")
    t=datetime.fromisoformat(value)
    if t.utcoffset() is None:raise ValueError("timezone")
    return t.astimezone(TW)

def _num(v):
    return type(v) in (float,int) and math.isfinite(v)

def _flag(v):
    return v is True or v is False or v is None

def _minute(day,i):return datetime.combine(day,time(9),TW)+timedelta(minutes=i)

def _identities(days=DAYS,symbols=SYMBOLS,offsets=SLOT_OFFSETS):
    return {(s,_minute(d,i),side) for d in days for s in symbols for i in offsets for side in ("LONG","SHORT")}

def parse_pack(pack,days=DAYS,symbols=SYMBOLS,offsets=SLOT_OFFSETS):
    """Reject omitted/opportunistically selected events and extra final data.
    Provenance is attestation, not authentication. Never expose input rows.
    """
    if not isinstance(pack,dict) or pack.get("schema")!=SCHEMA:
        raise ValueError("PACK_SCHEMA")
    if pack.get("sample") is not False or not isinstance(pack.get("attestations"),dict) or any(
        pack["attestations"].get(k) is not True for k in ATTEST):
        raise ValueError("AUTHORIZED_POINT_IN_TIME_ATTESTATIONS_REQUIRED")
    if not isinstance(pack.get("events"),list) or not isinstance(pack.get("sessions"),list):
        raise ValueError("PACK_SCHEMA")
    want=_identities(days,symbols,offsets);events={};bars={}
    for e in pack["events"]:
        if not isinstance(e,dict):raise ValueError("EVENT_SCHEMA")
        slot=_stamp(e.get("slot"));ident=(e.get("symbol"),slot,e.get("side"))
        if ident not in want or ident in events:raise ValueError("EVENT_IDENTITY_OR_DUPLICATE")
        known=_stamp(e.get("evidence_known_at"))
        if known.date()!=slot.date() or known>slot:
            raise ValueError("LOOKAHEAD_EVIDENCE")
        flags=e.get("evidence");paths=e.get("paths")
        if (not isinstance(flags,dict) or set(flags)!=set(SAFETY+CONTEXT)
            or not isinstance(paths,dict) or set(paths)!=set(PATHS)
            or not all(_flag(v) for v in (*flags.values(),*paths.values()))):
            raise ValueError("EVENT_EVIDENCE_SCHEMA")
        events[ident]=(flags,paths)
    if set(events)!=want:raise ValueError("EVENT_UNIVERSE_INCOMPLETE")
    want_sessions={(s,d) for s in symbols for d in days}
    for session in pack["sessions"]:
        if not isinstance(session,dict):raise ValueError("SESSION_SCHEMA")
        sym=session.get("symbol");day=date.fromisoformat(session.get("date"))
        ident=(sym,day)
        if ident not in want_sessions or ident in bars:raise ValueError("SESSION_IDENTITY_OR_DUPLICATE")
        if not isinstance(session.get("rows"),list):raise ValueError("SESSION_SCHEMA")
        bucket={};previous=None
        for b in session["rows"]:
            if not isinstance(b,dict):raise ValueError("BAR_SCHEMA")
            at=_stamp(b.get("date"))
            offset=int((at-_minute(day,0)).total_seconds()//60)
            if (at.date()!=day or at.second or at.microsecond or not 0<=offset<260 or
                (previous is not None and at<=previous)):
                raise ValueError("BAR_IDENTITY_OR_ORDER")
            previous=at
            o,h,l,c,v=(b.get(k) for k in ("open","high","low","close","volume"))
            if not all(_num(x) for x in (o,h,l,c,v)) or not (
                0<l<=min(o,c)<=max(o,c)<=h and v>0 and float(v).is_integer()):
                raise ValueError("BAR_OHLCV")
            bucket[at]=(float(o),float(h),float(l),float(c))
        bars[ident]=bucket
    if set(bars)!=want_sessions:raise ValueError("SESSION_UNIVERSE_INCOMPLETE")
    return events,bars

def outcome(slot,side,session):
    """One-minute latency, next open scenario, fixed stop/target, 29-bar path.
    Require full future path before any P&L claim; do not invent missing bars.
    Both-hit ambiguity takes stop first; adverse gaps get adverse open.
    This simplified event scenario cannot establish execution liquidity.
    """
    need=[slot+timedelta(minutes=i) for i in range(1,HORIZON+1)]
    if any(at not in session for at in need):return "PATH_UNVERIFIED",None
    rows=[session[at] for at in need]
    entry=rows[0][0]
    if entry>CAP:return "ENTRY_ABOVE_CAP",None
    sign=1 if side=="LONG" else -1
    risk=entry*STOP
    if not math.isfinite(risk) or risk<=0:return "PATH_UNVERIFIED",None
    stop=entry-sign*risk;target=entry+sign*risk*TARGET_R
    reason="TIME";exit_price=rows[-1][3]
    for o,h,l,c in rows:
        if side=="LONG":
            stop_hit=l<=stop;target_hit=h>=target
            if stop_hit:exit_price=min(o,stop);reason="STOP";break
            if target_hit:exit_price=target;reason="TARGET";break
        else:
            stop_hit=h>=stop;target_hit=l<=target
            if stop_hit:exit_price=max(o,stop);reason="STOP";break
            if target_hit:exit_price=target;reason="TARGET";break
    gross=sign*(exit_price-entry)
    cost=(entry+exit_price)*COST_BPS/10000
    values=((gross-cost)/risk,(gross-2*cost)/risk)
    return (reason,values) if all(math.isfinite(v) for v in values) else ("PATH_UNVERIFIED",None)

def metric(vals,index):
    if not vals:return {"evaluated_events":0,"mean_net_r":None,"win_rate":None,"net_r_sum":None}
    xs=[v[index] for v in vals]
    return {"evaluated_events":len(xs),"mean_net_r":round(statistics.fmean(xs),6),
            "win_rate":round(sum(x>0 for x in xs)/len(xs),6),"net_r_sum":round(sum(xs),6)}

def compare(events,bars,groups=GROUPS):
    reports={}
    for label,days in zip(("discovery","holdout"),groups):
        select={i:v for i,v in events.items() if i[1].date() in days}
        counts=Counter();modes={m:Counter() for m in MODES};returns={m:[] for m in MODES}
        positives=defaultdict(set)
        for (sym,slot,side),(flags,paths) in select.items():
            if any(v is True for v in paths.values()):positives[sym,slot].add(side)
        for (sym,slot,side),(flags,paths) in sorted(select.items()):
            counts["planned_opportunities"]+=1
            if any(flags[k] is False for k in SAFETY):counts["hard_safety_reject"]+=1;continue
            if any(flags[k] is None for k in SAFETY):
                counts["unknown_safety"]+=1;continue
            if any(v is None for v in paths.values()):
                counts["unknown_path_evidence"]+=1;continue
            if not any(paths.values()):counts["no_setup"]+=1;continue
            # Do not resolve a positive hypothesis using a missing opposite-side path.
            opposite="SHORT" if side=="LONG" else "LONG"
            other=select.get((sym,slot,opposite))
            if other is None or any(v is None for v in other[1].values()):
                counts["unknown_opposite_paths"]+=1;continue
            if len(positives[sym,slot])>1:counts["direction_conflict"]+=1;continue
            if any(flags[k] is None for k in CONTEXT):
                counts["unknown_paired_context"]+=1;continue
            counts["same_safe_setup_opportunities"]+=1
            passed=[m for m,required in MODES.items() if all(flags[k] is True for k in required)]
            for m in MODES:
                modes[m]["admitted" if m in passed else "context_rejected"]+=1
            if not passed:continue
            reason,value=outcome(slot,side,bars[sym,slot.date()])
            if reason=="PATH_UNVERIFIED":counts["unknown_future_path"]+=1
            for m in passed:
                modes[m][reason]+=1
                if value is not None:returns[m].append(value)
        unresolved=sum(counts[k] for k in ("unknown_safety","unknown_path_evidence",
                    "unknown_opposite_paths","unknown_paired_context","unknown_future_path"))
        # Entry cap is common, nonexecuted by design; no winner or loser is fabricated.
        # No complete-case-only return estimates when ANY opportunity is unresolved.
        reports[label]={"counts":dict(counts),"unresolved":unresolved,
            "modes":{m:{**dict(c),"normal":None,"double_cost":None} for m,c in modes.items()}}
        if not unresolved:
            for m in modes:
                reports[label]["modes"][m]["normal"]=metric(returns[m],0)
                reports[label]["modes"][m]["double_cost"]=metric(returns[m],1)
    complete=all(r["unresolved"]==0 for r in reports.values())
    # If either screen is incomplete, never present a selective comparative ranking.
    if not complete:
        for r in reports.values():
            for m in r["modes"].values():m["normal"]=m["double_cost"]=None
    return {**SAFE,"status":"EXPLORATORY_PAIRED_REVIEW_REQUIRED" if complete else "BLOCKED_PAIRED_EVIDENCE_INCOMPLETE",
        "strategy_evaluated":complete,"blocks":reports,
        "comparison_scope":"identical standalone event outcomes; not a portfolio; no promotion"}

def initial():
    return {**SAFE,"status":"BLOCKED_AUTHORIZED_PAIRED_PACK_REQUIRED",
        "strategy_evaluated":False,"plan":plan()}

def run(path):
    try:
        with Path(path).open("rb") as f:payload=f.read(MAX_BYTES+1)
        if len(payload)>MAX_BYTES:raise ValueError("PACK_TOO_LARGE")
        pack=json.loads(payload);del payload
        events,bars=parse_pack(pack);del pack
        return {**compare(events,bars),"plan":plan()}
    except (ValueError,TypeError,KeyError,AttributeError,OverflowError,ZeroDivisionError,OSError):
        # Do not echo arbitrary input, secrets, paths or data rows.
        return {**initial(),"status":"BLOCKED_PACK_INVALID_OR_UNAVAILABLE"}

def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run",metavar="AUTHORIZED_PACK",help="existing authorized offline JSON pack only")
    args=parser.parse_args(argv)
    if args.run:
        print("Offline four-mode paired replay. Input must have lawful, full point-in-time evidence. No API, final, order or push.",file=sys.stderr)
        try:confirmed=input("Type RESEARCH to confirm authorized personal use: ").strip()=="RESEARCH"
        except (EOFError,KeyboardInterrupt):confirmed=False
        r=run(args.run) if confirmed else initial()
    else:r=initial()
    print(json.dumps(r,ensure_ascii=True,allow_nan=False,indent=2))
    return 0 if r["status"]=="EXPLORATORY_PAIRED_REVIEW_REQUIRED" else 2
if __name__=="__main__":raise SystemExit(main())

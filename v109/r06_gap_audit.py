"""R06: explain missing regular-session minutes without inventing prices.

A missing minute is not proof of provider failure. Fugle documents that
no-trade minutes emit no candle. Independent coverage evidence, when
lawfully available, can distinguish reported no-trade from conflicts.
Evidence is caller-attested, not independently authenticated. Even a
corroborated no-trade gap is not eligible for the R04 dense-grid replay.
No API, trading, disk writes, or credential handling.
"""
from collections import Counter
from datetime import datetime, date, time, timedelta, timezone
import math

TW = timezone(timedelta(hours=8))
START = time(9)
N = 260
# Chronologically consecutive completed sessions preceding R05's 12/18 pilot.
# Two different equities, tech and finance; chosen for QA, not returns.
PILOT_DATES = tuple(date(2026, 12, x) for x in (14,15,16,17))
PILOT_SYMBOLS = ("2303", "2884")
PILOT = tuple((s,d) for d in PILOT_DATES for s in PILOT_SYMBOLS)
EXCLUDED_DATES = frozenset((*PILOT_DATES,date(2026,12,18)))


def _finite(v):
    return type(v) in (int,float) and math.isfinite(v)


def _stamp(value):
    t = datetime.fromisoformat(value)
    if t.utcoffset() is None:
        raise ValueError("timezone required")
    t = t.astimezone(TW)
    if t.second or t.microsecond:
        raise ValueError("minute boundary")
    return t


def _runs(indices):
    runs=[]
    for i in sorted(indices):
        if not runs or i!=runs[-1][-1]+1:
            runs.append([i])
        else:
            runs[-1].append(i)
    return runs


def _external(evidence, symbol, day, exchange):
    """Optional independent all-session minute status, not inferred from
    a daily OHLC/volume report or the same provider response. The caller
    must attest original, independent board-lot trade coverage and rights.
    """
    if evidence is None:
        return None
    if (not isinstance(evidence,dict) or evidence.get("symbol")!=symbol
        or evidence.get("date")!=day.isoformat() or evidence.get("exchange")!=exchange
        or evidence.get("scope")!="regular_board_lot_0900_1319"
        or evidence.get("independent_source_attested") is not True
        or evidence.get("complete_coverage_attested") is not True
        or evidence.get("authorized_personal_use") is not True
        or not isinstance(evidence.get("minute_status"),dict)):
        raise ValueError("evidence metadata")
    start=datetime.combine(day,START,TW)
    want={(start+timedelta(minutes=i)).strftime("%H:%M"):i for i in range(N)}
    rows=evidence["minute_status"]
    if set(rows)!=set(want) or any(v not in ("TRADED","NO_TRADE","UNKNOWN") for v in rows.values()):
        raise ValueError("evidence coverage/schema")
    return {want[k]:v for k,v in rows.items()}


def audit(payload,symbol,day,exchange="TWSE",evidence=None):
    """Return anonymized counts only; don't persist rows, times or prices.
    Invalid rows, transport failures and absent trades are distinct.
    """
    if type(day) is not date or day.weekday()>=5 or not isinstance(symbol,str):
        raise ValueError("session identity")
    start=datetime.combine(day,START,TW)
    invalid=Counter();seen=set();present=set();prev=None
    if (not isinstance(payload,dict) or payload.get("sample") or payload.get("symbol")!=symbol
        or payload.get("exchange") not in (exchange,exchange.upper())
        or payload.get("type") not in (None,"EQUITY")
        or str(payload.get("timeframe"))!="1" or payload.get("sort")!="asc"
        or payload.get("adjusted") is True or not isinstance(payload.get("data"),list)):
        return {"status":"INVALID_METADATA","observed":None,"missing":None,
                "dense_eligible":False,"independent_evidence_verified":False}
    for raw in payload["data"]:
        try:
            at=_stamp(raw["date"])
            if at.date()!=day or not (time(9)<=at.time()<time(13,25) or at.time()==time(13,30)):
                raise ValueError("session")
        except (ValueError,TypeError,KeyError,AttributeError,OverflowError):
            invalid["timestamp_or_session"]+=1;continue
        duplicate=at in seen
        if duplicate:
            invalid["duplicate"]+=1
        elif prev is not None and at<=prev:
            invalid["out_of_order"]+=1
        seen.add(at);prev=at
        try:
            o,h,l,c,v=(raw[k] for k in ("open","high","low","close","volume"))
            if not all(_finite(x) for x in (o,h,l,c,v)) or not (
                    0<l<=min(o,c)<=max(o,c)<=h and v>0 and float(v).is_integer()):
                raise ValueError("invalid OHLCV")
        except (ValueError,TypeError,KeyError,AttributeError,OverflowError):
            invalid["ohlcv"]+=1;continue
        i=int((at-start).total_seconds()//60)
        if 0<=i<N and not duplicate:
            present.add(i)
    missing=set(range(N))-present
    runs=_runs(missing)
    lead= len(runs[0]) if runs and runs[0][0]==0 else 0
    # All-absent is a single leading run, not counted twice.
    tail=len(runs[-1]) if runs and runs[-1][-1]==N-1 and lead!=N else 0
    reasons=Counter()
    conflicts=0
    try:
        ext=_external(evidence,symbol,day,exchange)
    except (ValueError,TypeError,AttributeError):
        ext=None;invalid["evidence_schema"]+=1
    for i in missing:
        v=ext.get(i) if ext is not None else None
        reasons[{"TRADED":"reported_trade_missing_candle",
                 "NO_TRADE":"reported_no_trade",
                 "UNKNOWN":"unresolved"}.get(v,"unresolved")]+=1
    if ext is not None:
        conflicts=sum(ext[i]=="NO_TRADE" for i in present)
    status=("INVALID_ROWS_OR_EVIDENCE" if invalid else
            "CROSS_SOURCE_CONFLICT" if conflicts or reasons["reported_trade_missing_candle"] else
            "DENSE_GRID_COMPLETE" if not missing else "SPARSE_NOT_ADMITTED")
    return {"status":status,"observed":len(present),"missing":len(missing),
            "missing_runs":len(runs),"longest_missing_run":max(map(len,runs),default=0),
            "leading_missing":lead,"trailing_missing":tail,
            "interior_missing":len(missing)-lead-tail,"invalid":dict(invalid),
            "gap_reasons":dict(reasons),"observed_vs_no_trade_conflicts":conflicts,
            "independent_evidence_attested":ext is not None,
            "independent_evidence_verified":False,
            "dense_eligible":status=="DENSE_GRID_COMPLETE"}

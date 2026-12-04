"""Independent candidate pool, synthetic fixture only, no live import."""
from datetime import date,timedelta
from v1071.strategy import numeric
from v109.coverage_study import request_bound,rotation

def independent_pool(payload, trading_day, *, min_turnover):
    """Prior completed session liquidity, not yesterday's change or open gap.
    No current-session data or actual symbols are accepted in this study.
    Eligibility flags are fixture metadata, not broker verification.
    """
    if type(trading_day) is not date or trading_day.weekday()>=5:
        raise ValueError("weekday fixture required")
    if not numeric(min_turnover) or min_turnover<=0:
        raise ValueError("explicit positive liquidity threshold required")
    if not isinstance(payload,dict) or payload.get("sample") is not True:
        raise ValueError("synthetic only")
    previous=trading_day-timedelta(days=1)
    while previous.weekday()>=5:previous-=timedelta(days=1)
    if payload.get("as_of")!=previous.isoformat():
        raise ValueError("previous completed weekday fixture required")
    rows=payload.get("rows")
    if not isinstance(rows,list) or len(rows)>10000:
        raise ValueError("invalid fixture rows")
    seen=set();eligible=[]
    for row in rows:
        if not isinstance(row,dict):raise ValueError("invalid row")
        symbol=row.get("symbol")
        if (type(symbol) is not str or not symbol.startswith("fixture-")
            or symbol in seen or row.get("date")!=previous.isoformat()):
            raise ValueError("duplicate, real or wrong-date candidate")
        seen.add(symbol)
        turnover=row.get("turnover")
        if not numeric(turnover) or turnover<0:
            raise ValueError("invalid liquidity")
        if any(type(row.get(k)) is not bool for k in ("normal_equity","buy_daytrade","sell_daytrade")):
            raise ValueError("missing fixture eligibility")
        if row["normal_equity"] and row["buy_daytrade"] and turnover>=min_turnover:
            eligible.append({"symbol":symbol,"turnover":turnover,
                             "long_eligible":True,"short_eligible":row["sell_daytrade"]})
    return tuple(sorted(eligible,key=lambda x:(-x["turnover"],x["symbol"])))

def minute_plan(ranked, minute_index):
    """Two anchors and up to five rotating slots; no added per-round width.
    2+6*7=44 modeled calls; actual rolling 60s budget remains PR48's gate.
    """
    if (type(ranked) is not tuple or len(ranked)>10000
        or any(not isinstance(r,dict) or type(r.get("symbol")) is not str
               or not r["symbol"].startswith("fixture-") for r in ranked)
        or len({r["symbol"] for r in ranked})!=len(ranked)):
        raise ValueError("unique synthetic ranked pool required")
    rows=rotation(ranked,minute_index,n=7,anchors=2)
    return {"candidates":tuple(rows),"modeled_request_bound":request_bound(len(rows)),
            "sample":True,"push_allowed":False,"place_order":False}

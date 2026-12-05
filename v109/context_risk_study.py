"""Synthetic event timing and portfolio concentration diagnostics only.
No account access, order admission, ranking, news fetching or weight updates.
"""
from datetime import datetime
from collections import defaultdict
from math import sqrt
from v1071.strategy import numeric

def visible_events(payload,cutoff):
    """Only first publication AND observation before cutoff are visible.
    Caller-provided provenance is not independent news verification.
    """
    if not isinstance(payload,dict) or payload.get("sample") is not True or not isinstance(cutoff,datetime) or cutoff.utcoffset() is None:
        raise ValueError("aware synthetic event study required")
    seen=set();counts=defaultdict(int);future=0
    for row in payload["events"]:
        key=row["id"]
        if not isinstance(key,str) or not key.startswith("fixture-") or key in seen:
            raise ValueError("unique fixture event required")
        seen.add(key)
        if row["kind"] not in ("earnings","revenue","material_disclosure","policy","other") or not isinstance(row["source"],str) or not row["source"].strip():
            raise ValueError("event classification and provenance required")
        pub,seen_at=(datetime.fromisoformat(row[k]) for k in ("published_at","observed_at"))
        if pub.utcoffset() is None or seen_at.utcoffset() is None or seen_at<pub:
            raise ValueError("invalid point-in-time contract")
        if seen_at<=cutoff:counts[row["kind"]]+=1
        else:future+=1
    return {"visible_counts":dict(counts),"excluded_future_events":future,"sample":True,"push_allowed":False}

def exposure(payload,*,equity,market_shock):
    """Gross industry concentration and signed uniform price shock.
    No offset assumption for gross concentration; no margin/liquidation model.
    """
    if (not isinstance(payload,dict) or payload.get("sample") is not True or not numeric(equity) or equity<=0
        or not numeric(market_shock) or not -1<market_shock<1):
        raise ValueError("explicit synthetic equity/shock required")
    sector=defaultdict(float);gross=net=0.;seen=set()
    for p in payload["positions"]:
        symbol=p["symbol"];amount=p["notional"]
        if (not isinstance(symbol,str) or not symbol.startswith("fixture-") or symbol in seen
            or not isinstance(p["sector"],str) or not p["sector"].strip()
            or p["side"] not in ("LONG","SHORT") or not numeric(amount) or amount<=0):
            raise ValueError("invalid unique fixture position")
        seen.add(symbol);sector[p["sector"]]+=amount;gross+=amount
        net+=amount if p["side"]=="LONG" else -amount
    return {"gross_equity_fraction":gross/equity,"net_equity_fraction":net/equity,
            "sector_gross_fraction":{k:v/gross for k,v in sector.items()} if gross else {},
            "uniform_shock_pnl_fraction":net*market_shock/equity,
            "all_positions_adverse_pnl_fraction":-gross*abs(market_shock)/equity,
            "sample":True,"order_allowed":False}

def correlation(a,b,*,min_pairs):
    """Pearson of explicitly aligned, dated synthetic returns; no fill-forward."""
    if type(min_pairs) is not int or min_pairs<3 or not isinstance(a,dict) or not isinstance(b,dict):
        raise ValueError("aligned return maps and sample minimum required")
    if set(a)!=set(b):raise ValueError("unaligned returns")
    if any(not isinstance(k,str) or not numeric(a[k]) or not numeric(b[k]) for k in a):
        raise ValueError("invalid returns")
    n=len(a)
    if n<min_pairs:return {"pairs":n,"pearson":None}
    x=[a[k] for k in sorted(a)];y=[b[k] for k in sorted(a)]
    mx=sum(x)/n;my=sum(y)/n
    xx=sum((z-mx)**2 for z in x);yy=sum((z-my)**2 for z in y)
    return {"pairs":n,"pearson":max(-1.,min(1.,sum((u-mx)*(v-my) for u,v in zip(x,y))/sqrt(xx*yy))) if xx and yy else None}

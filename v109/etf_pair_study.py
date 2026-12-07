"""Two fixed ETF research paths; synthetic data only, no network or push."""
from v109.independent_m1_research import build_snapshot
from v109.coverage_strategy_study import patterns_snapshot

PRODUCTS={"00631L":2,"00632R":-1}

def study_pair(payloads,now):
    """Independent ETF price patterns, shared existing pattern engine.
    ETF price direction and implied reference exposure are distinct.
    Missing/invalid data for one product never blocks the other.
    No assertion that reference index itself has the same signal.
    """
    if not isinstance(payloads,dict) or set(payloads)-set(PRODUCTS):
        raise ValueError("only the two explicit ETF fixtures are supported")
    rows={}
    for symbol,multiple in PRODUCTS.items():
        base={"symbol":symbol,"daily_target_multiple":multiple,
              "sample":True,"direction":"WAIT","hypotheses":(),
              "etf_bias":"UNKNOWN","implied_market_exposure":"UNKNOWN",
              "push_allowed":False,"place_order":False}
        if symbol not in payloads:
            rows[symbol]={**base,"status":"missing_data"}
            continue
        try:
            p=payloads[symbol]
            if not isinstance(p,dict) or p.get("symbol")!=symbol:
                raise ValueError("fixture symbol mismatch")
            snap=build_snapshot(p,now)
        except (ValueError,TypeError,KeyError,AttributeError,OverflowError):
            rows[symbol]={**base,"status":"invalid_data"}
            continue
        if len(snap.get(1))<7:
            rows[symbol]={**base,"status":"insufficient_closed_bars"}
            continue
        g=patterns_snapshot(snap)["hypotheses"]
        side=g[0][0] if len(g)==1 else "CONFLICT" if g else "WAIT"
        exposure=("UP" if (side=="LONG")== (multiple>0) else "DOWN") if side in ("LONG","SHORT") else side
        rows[symbol]={**base,"status":"research_only","hypotheses":g,
                      "etf_bias":side,"implied_market_exposure":exposure,
                      "closed_at":snap.closed_at.isoformat()}
    a,b=(rows[k]["implied_market_exposure"] for k in PRODUCTS)
    agreement=("ALIGNED" if a==b else "DIVERGENT") if a in ("UP","DOWN") and b in ("UP","DOWN") else "UNCONFIRMED"
    return {"sample":True,"direction":"WAIT","products":rows,
            "pair_context":agreement,"pair_is_entry_gate":False,
            "push_allowed":False,"place_order":False}

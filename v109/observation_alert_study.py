"""Offline C observation policy study. Never emits a real signal or sends data.
Input must be explicitly synthetic. A and B production files remain unchanged.
"""
from datetime import datetime
from copy import deepcopy
from v1071.strategy import TW, candle_time, numeric, evaluate, evaluate_balanced_candidate
from v108.signal_bridge import BALANCED_CHECKS

HARD = frozenset(("first5m_direction", "vwap", "market_and_sector",
                  "daytrade_qualification", "private_license_acknowledged"))

def study(symbol, quote, candles, prior_volume, context, now, *, prior_change):
    if not isinstance(now, datetime) or now.tzinfo is None:
        raise ValueError("explicit fixture time required")
    if not all(isinstance(x, dict) and x.get("sample") is True
               for x in (quote, candles, context)):
        raise ValueError("synthetic fixtures only")
    def output(tier="NONE", side=None):
        return {"direction":"WAIT", "sample":True, "study_tier":tier,
                "study_side":side, "push_allowed":False,
                "trade_action_enabled":False, "place_order":False}
    if not numeric(prior_volume) or prior_volume < 500 or not numeric(prior_change) or not 1.5 <= abs(prior_change) <= 5:
        return output()
    # Local copies for existing evaluator prechecks only. Never return their
    # direction, identifier or verification metadata to any caller.
    q, bars, ctx = deepcopy((quote, candles, context))
    for x in (q, bars, ctx):
        x["sample"] = False
    now = now.astimezone(TW)
    a = evaluate(symbol,q,bars,prior_volume,ctx,now)
    b = evaluate_balanced_candidate(symbol,q,bars,prior_volume,ctx,now)
    checks=b.get("checks",{})
    if set(checks)!=BALANCED_CHECKS or not all(checks[k] is True for k in HARD):
        return output()
    if 2 <= abs(prior_change) <= 4 and a["direction"] in ("LONG_CONDITIONS","SHORT_CONDITIONS"):
        return output("A","LONG" if a["direction"]=="LONG_CONDITIONS" else "SHORT")
    if b["direction"] in ("BALANCED_LONG_PREVIEW","BALANCED_SHORT_PREVIEW"):
        return output("B","LONG" if b["direction"]=="BALANCED_LONG_PREVIEW" else "SHORT")
    # Reuse the same candle validity and time criteria as B. For C require
    # complete valid opening bars and a completed post-opening breakout,
    # still held by the latest price. No retest confirmation required.
    minutes={}
    try:
        for bar in bars["data"]:
            t=candle_time(bar.get("date"))
            if t.date()!=now.date() or t>now:
                continue
            if not all(numeric(bar.get(k)) and bar[k]>0 for k in ("open","high","low","close")):
                continue
            if not numeric(bar.get("volume")) or bar["volume"]<0:
                continue
            if bar["high"]<max(bar["open"],bar["close"]) or bar["low"]>min(bar["open"],bar["close"]):
                continue
            minute=t.strftime("%H:%M")
            if minute in minutes:
                return output()
            minutes[minute]=bar
        opening=[minutes["09:0"+str(i)] for i in range(5)]
        o=opening[0]["open"]; c=opening[-1]["close"]
        h=max(x["high"] for x in opening); l=min(x["low"] for x in opening)
        gap=(o/q["previousClose"]-1)*100
        d=1 if gap>0 else -1 if gap<0 else 0
        if not d or h<=l:
            return output()
        wick=(h-c if d==1 else c-l)/(h-l)
        ratio=sum(x["volume"] for x in opening)/prior_volume
        boundary=h if d==1 else l
        after=[minutes[k] for k in sorted(minutes) if "09:05"<=k<now.strftime("%H:%M")]
        if (0.5<=abs(gap)<=6 and wick<=.40 and ratio>=.03
            and any(d*(x["close"]-boundary)>0 for x in after)
            and d*(q["closePrice"]-boundary)>0):
            return output("C","LONG" if d==1 else "SHORT")
    except (KeyError,TypeError,ValueError,OverflowError):
        return output()
    return output()

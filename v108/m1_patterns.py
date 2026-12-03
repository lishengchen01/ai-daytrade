"""M1 independent-pattern aggregate shadow probe on already admitted scan data.
Not a new trading strategy approval. No market requests, storage or push.
Scope remains existing prior-day pool and verified peer data; reverse direction
research does not remove old strategy gates. Account/cost sources unavailable.
"""
from datetime import timedelta
from v1071.strategy import TW,candle_time,microseconds_to_time,numeric

def probe(symbol,quote,candles,context,now):
    out={}
    try:
        if any(x.get("sample") for x in (quote,candles,context)):return {}
        slot=now.astimezone(TW).replace(second=0,microsecond=0)
        m=candles["data"]
        if len(m)<6 or candle_time(m[-1]["date"])!=slot-timedelta(minutes=1):return {}
        latest,prev=m[-1],m[-2]
        paths=(("M1開盤區間突破研究",m[:5]),("M1獨立結構突破研究",m[-6:-1]))
        found={}
        for name,w in paths:
            hi=max(b["high"] for b in w);lo=min(b["low"] for b in w)
            if hi<=lo:continue
            if prev["close"]<=hi<latest["close"]:found.setdefault(1,[]).append((name,hi))
            if prev["close"]>=lo>latest["close"]:found.setdefault(-1,[]).append((name,lo))
        for d,paths in found.items():
            for name,_ in paths:out[name]=1
            out["M1同棒獨立方向研究"]=out.get("M1同棒獨立方向研究",0)+1
            last=microseconds_to_time(quote["lastTrade"]["time"])
            checked=candle_time(context["verified_at"])
            elig=context["eligibility"][symbol]
            today=slot.date().isoformat()
            price=quote["closePrice"];vwap=quote["avgPrice"]
            if (quote.get("symbol")==symbol and quote.get("date")==today
                and quote.get("isTrial") is not True
                and not (quote.get("tradingHalt") or {}).get("isHalted")
                and all(numeric(v) and v>0 for v in (price,vwap))
                and timedelta(0)<=now-last<=timedelta(seconds=90) and last.date()==slot.date()
                and timedelta(0)<=now-checked<=timedelta(seconds=90)
                and context.get("is_trade_day") is True and context.get("trading_date")==today
                and context.get("source") and context.get("eligibility_source")
                and context.get("licensed_private_use") is True
                and elig.get("date")==today and elig.get("buy_then_sell") is True
                and (d==1 or elig.get("sell_then_buy") is True)
                and d*(price-vwap)>0 and any(d*(price-boundary)>0 for _,boundary in paths)
                and context.get("market_direction")==d and context.get("sector_directions",{}).get(symbol)==d):
                out["M1研究方向及資格核對通過"]=out.get("M1研究方向及資格核對通過",0)+1
                # No cost or account source is available. Never manufacture
                # a trade plan, lots, return or a formal signal.
                out["M1研究未取得成本帳戶禁止核准"]=out.get("M1研究未取得成本帳戶禁止核准",0)+1
    except (KeyError,ValueError,TypeError,AttributeError,OverflowError,OSError):
        return {}
    return out

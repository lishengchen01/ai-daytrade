"""Synthetic-only A/B threshold study, not imported by production.
Derived from v1071/strategy.py blob 0e4a5740b96af960527f7b61cf26eb8c7ad21ce9.
No network, real quotes, live scanner, push, or orders. All results are WAIT.
"""
from datetime import datetime, time, timedelta
from v1071.strategy import TW, numeric, microseconds_to_time, candle_time, breakout_retest

def result(symbol, direction="WAIT", reason="offline_only", checks=None, sample=True):
    c=checks or {}
    return {"direction":"WAIT","sample":True,"research_pass":len(c)==9 and all(v is True for v in c.values()),
            "checks":c,"reason":reason,"trade_action_enabled":False,"place_order":False}

def _study(symbol, quote, candles, prior_volume, context, now, gap_min, gap_max, end_max, vol_min):
    # Exact baseline prechecks, except this study accepts only synthetic fixtures.
    now = (now or datetime.now(TW)).astimezone(TW)
    today = now.date().isoformat()
    status = {}
    if not isinstance(quote, dict) or not isinstance(candles, dict):
        return result(symbol, reason="行情格式錯誤")
    if not all(x.get("sample") is True for x in (context, quote, candles)):
        return result(symbol, reason="synthetic_only")
    if now.weekday() >= 5 or not time(9, 5) <= now.time() <= time(13, 20):
        return result(symbol, reason="非台股正常進場時段")
    if context.get("trading_date") != today or context.get("is_trade_day") is not True:
        return result(symbol, reason="交易日尚未由獨立來源確認")
    if quote.get("symbol") != symbol or candles.get("symbol") != symbol or quote.get("date") != today or candles.get("date") != today:
        return result(symbol, reason="行情股票或日期不一致")
    if quote.get("isTrial") is True or quote.get("tradingHalt", {}).get("isHalted") is True:
        return result(symbol, reason="試撮或暫停交易")
    try:
        last = microseconds_to_time(quote.get("lastTrade", {}).get("time"))
        if last > now or now - last > timedelta(seconds=90) or last.date() != now.date():
            return result(symbol, reason="最後成交時間過期／未來")
    except (ValueError, OverflowError, OSError):
        return result(symbol, reason="缺少有效最後成交時間")
    prices = [quote.get("previousClose"), quote.get("closePrice"), quote.get("avgPrice")]
    if not all(numeric(v) and v > 0 for v in prices):
        return result(symbol, reason="缺少昨收、最新成交價或當日成交均價")
    if not numeric(prior_volume) or prior_volume <= 0:
        return result(symbol, reason="前交易日成交量不足")
    raw = candles.get("data")
    if not isinstance(raw, list):
        return result(symbol, reason="缺少分鐘K線")
    by_minute = {}
    try:
        for b in raw:
            t = candle_time(b.get("date"))
            if t.date().isoformat() != today or t > now:
                continue
            if not all(numeric(b.get(k)) and b.get(k) > 0 for k in ("open", "high", "low", "close")):
                continue
            if not numeric(b.get("volume")) or b["volume"] < 0:
                continue
            if b["high"] < max(b["open"], b["close"]) or b["low"] > min(b["open"], b["close"]):
                continue
            minute = t.strftime("%H:%M")
            if minute in by_minute:  # duplicate data is unsafe
                return result(symbol, reason="分鐘K線時間重複")
            by_minute[minute] = b
    except (ValueError, TypeError):
        return result(symbol, reason="分鐘K線時間或欄位錯誤")
    first_minutes = ["09:0" + str(i) for i in range(5)]
    if any(m not in by_minute for m in first_minutes):
        return result(symbol, reason="首根五分鐘K尚未完整")
    first = [by_minute[m] for m in first_minutes]
    o, h, l, c = first[0]["open"], max(x["high"] for x in first), min(x["low"] for x in first), first[-1]["close"]
    volume = sum(x["volume"] for x in first)
    if h <= l or volume <= 0:
        return result(symbol, reason="首根五分K振幅／成交量無效")
    gap = (o / quote["previousClose"] - 1) * 100
    d = 1 if gap > 0 else -1 if gap < 0 else 0
    wick = (h - c if d == 1 else c - l) / (h - l)
    ratio = volume / prior_volume
    status["gap2to4"] = (gap_min <= abs(gap) <= gap_max)
    status["first5m_direction"] = d != 0 and d * (c - o) > 0
    status["close_end_wick20pct"] = wick <= end_max
    status["first5m_volume10pct"] = ratio >= vol_min
    status["vwap"] = d != 0 and d * (quote["closePrice"] - quote["avgPrice"]) > 0
    verify_time = context.get("verified_at")
    try:
        verified = candle_time(verify_time)
    except (ValueError, TypeError):
        verified = None
    provenance = context.get("source") and context.get("eligibility_source")
    context_fresh = bool(provenance and verified and verified.date() == now.date()
                         and verified <= now and now - verified <= timedelta(seconds=90))
    status["market_and_sector"] = bool(context_fresh and d != 0 and
         context.get("market_direction") == d and context.get("sector_directions", {}).get(symbol) == d)
    after = [by_minute[k] for k in sorted(by_minute) if "09:05" <= k < now.strftime("%H:%M")]
    status["breakout_retest"] = d != 0 and breakout_retest(after, d, h, l)
    elig = context.get("eligibility", {}).get(symbol, {})
    status["daytrade_qualification"] = bool(context_fresh and
        elig.get("date") == today and elig.get("buy_then_sell") is True and
        (d == 1 or elig.get("sell_then_buy") is True))
    # Even a full technical match cannot override false/unknown licensing.
    status["private_license_acknowledged"] = context.get("licensed_private_use") is True
    return result(symbol, reason="offline_only", checks=status)

def compare(symbol, quote, candles, prior_volume, context, now):
    """Same synthetic observation, two fixed policies. No live data accepted."""
    if not isinstance(now,datetime) or now.tzinfo is None:
        raise ValueError("explicit fixture time required")
    if not all(isinstance(x,dict) and x.get("sample") is True for x in (quote,candles,context)):
        raise ValueError("synthetic fixtures only")
    return {"A":_study(symbol,quote,candles,prior_volume,context,now,2,4,.20,.10),
            "B":_study(symbol,quote,candles,prior_volume,context,now,1,5,.30,.05)}

def prior_filter(row):
    """Synthetic previous-day prefilter comparison, no candidate symbols emitted."""
    if not isinstance(row,dict) or row.get("sample") is not True:
        raise ValueError("synthetic fixtures only")
    change,volume=row.get("change"),row.get("volume")
    ok=numeric(change) and numeric(volume) and volume>=500
    return {"A":bool(ok and 2<=abs(change)<=4),"B":bool(ok and 1.5<=abs(change)<=5)}

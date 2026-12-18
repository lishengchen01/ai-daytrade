"""Fugle REAL stock data -> qualified private research signals. Never a broker order.
All sources fail CLOSED. Market and industry checks are inferred from actual Fugle
index/peer data, not from simulation/checkboxes.
"""
from datetime import datetime, timedelta, time, timezone
from zoneinfo import ZoneInfo
import json
import os
import urllib.request
import urllib.error

from .fugle import FugleClient
from .strategy import evaluate, evaluate_balanced_candidate, microseconds_to_time

TW = ZoneInfo("Asia/Taipei")
DAILY_URL = "https://lishengchen01.github.io/ai-daytrade/quotes.json"
REQUIRED = ("date", "symbol")
OWNER_NOTIFICATION_MAX_PRICE_TWD = 100


def owner_notification_price_ok(price):
    """Latest verified per-share TWD price; missing or invalid fails closed."""
    return _finite(price) and price <= OWNER_NOTIFICATION_MAX_PRICE_TWD

# User-facing diagnostics ONLY; these are aggregated counts of false boolean
# gates from the existing evaluate() output. They do not alter decisions.
STRATEGY_DIAGNOSTIC_NAMES = {
    "gap2to4": "跳空幅度未達2至4%",
    "balanced_gap1to5": "B跳空幅度未達1至5%",
    "balanced_end_wick30pct": "B收盤端影線超過30%",
    "balanced_first5m_volume5pct": "B首五分鐘量未達昨日5%",
    "first5m_direction": "首根五分鐘K方向未符合",
    "close_end_wick20pct": "首根五分鐘K影線超過20%",
    "first5m_volume10pct": "前五分鐘成交量未達昨日10%",
    "vwap": "VWAP同方向條件未符合",
    "market_and_sector": "大盤與族群同方向條件未符合",
    "breakout_retest": "突破後回踩條件未符合",
    "daytrade_qualification": "個股現股當沖資格未完整核實",
    "private_license_acknowledged": "私人授權條件未確認",
}

# Use an allow-list rather than putting arbitrary third-party error strings
# into diagnostic logs. These are emitted before evaluate() reaches its gates.
STRATEGY_PRECHECK_REASONS = {
    "行情格式錯誤", "合成資料禁止觸發真實訊號",
    "非台股正常進場時段", "交易日尚未由獨立來源確認",
    "行情股票或日期不一致", "試撮或暫停交易",
    "最後成交時間過期／未來", "缺少有效最後成交時間",
    "缺少昨收、最新成交價或當日成交均價",
    "前交易日成交量不足", "缺少分鐘K線", "分鐘K線時間重複",
    "分鐘K線時間或欄位錯誤", "首根五分鐘K尚未完整",
    "首根五分K振幅／成交量無效",
}



def _finite(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and 0 < v < float("inf")


def _valid_quote(q, symbol, now, expected_type="EQUITY"):
    if not isinstance(q, dict) or q.get("date") != now.date().isoformat() or q.get("symbol") != symbol:
        return False
    if q.get("type") != expected_type or q.get("isTrial") is True:
        return False
    if q.get("tradingHalt") and q["tradingHalt"].get("isHalted"):
        return False
    t = (q.get("lastTrade") or {}).get("time") if expected_type == "EQUITY" else (
        q.get("closeTime") or q.get("lastUpdated") or (q.get("total") or {}).get("time"))
    if not _finite(t):
        return False
    try:
        last = microseconds_to_time(t)
    except (ValueError, OverflowError, OSError):
        return False
    return now >= last and now - last <= timedelta(seconds=90) and all(
        _finite(q.get(k)) for k in ("previousClose", "closePrice"))


def _quote_rejection_reason(q, symbol, now, expected_type="EQUITY"):
    """Categorize a previously rejected quote without revealing quote contents.

    Diagnostic ONLY; _valid_quote continues to make every trading qualification
    decision with its existing fail-closed freshness rules.
    """
    if not isinstance(q, dict):
        return "行情結構異常"
    if q.get("symbol") != symbol or q.get("date") != now.date().isoformat():
        return "行情代碼或交易日期不符"
    if q.get("type") != expected_type:
        return "行情類型不符"
    if q.get("isTrial") is True or (
            isinstance(q.get("tradingHalt"), dict) and
            q["tradingHalt"].get("isHalted")):
        return "試撮或暫停交易"
    t = (q.get("lastTrade") or {}).get("time") if expected_type == "EQUITY" else (
        q.get("closeTime") or q.get("lastUpdated") or (q.get("total") or {}).get("time"))
    if not _finite(t):
        return "最後成交時間缺失或無效"
    try:
        last = microseconds_to_time(t)
    except (ValueError, OverflowError, OSError):
        return "最後成交時間格式錯誤"
    if now < last:
        return "行情時間晚於檢查時間"
    if now - last > timedelta(seconds=90):
        return "最後成交已超過90秒"
    if not all(_finite(q.get(k)) for k in ("previousClose", "closePrice")):
        return "前收盤或最後成交價缺失"
    return "其他未通過的行情驗證"


def _direction(q):
    a, b = q["closePrice"], q["previousClose"]
    return 1 if a > b else -1 if a < b else 0


def _get_daily(url=DAILY_URL):
    # No Fugle API key in this request; public daily TWSE/TPEx candidate source.
    with urllib.request.urlopen(urllib.request.Request(
        url, headers={"User-Agent": "PrivateDaytrade-v1071"}), timeout=12) as response:
        j = json.load(response)
    if not isinstance(j, dict) or not isinstance(j.get("rows"), list) or not j.get("fetched"):
        raise ValueError("缺少已更新的官方盤後初篩資料；停止掃描")
    return j


def _get_daily_candidate():
    # Public TWSE/TPEx snapshot only. A single bounded timeout retry; never
    # substitute an older file, never retry malformed payloads.
    try:
        return _get_daily()
    except (TimeoutError, urllib.error.URLError) as exc:
        if isinstance(exc, urllib.error.URLError) and not isinstance(exc.reason, TimeoutError):
            raise
        return _get_daily()


class _CoverageBudget:
    """One candidate round, at most the existing client ceiling of 45 calls.

    Counts attempted transport methods, including failures. This is NOT an
    account-wide limiter and does not replace FugleClient's rolling limiter.
    No caching, extra process, or automatic Fugle retry.
    """
    LIMIT = 45

    def __init__(self, client):
        self.client = client
        self.calls = 0

    def _call(self, name, *args, **kwargs):
        if self.calls >= self.LIMIT:
            raise RuntimeError("candidate request budget exhausted")
        self.calls += 1
        return getattr(self.client, name)(*args, **kwargs)

    def capture_daily(self,daily,picks):
        fn=getattr(self.client,'capture_daily',None)
        if callable(fn):fn(daily,picks)

    def ticker(self, *args, **kwargs):
        return self._call("ticker", *args, **kwargs)

    def tickers(self, *args, **kwargs):
        return self._call("tickers", *args, **kwargs)

    def quote(self, *args, **kwargs):
        return self._call("quote", *args, **kwargs)

    def minute_candles(self, *args, **kwargs):
        return self._call("minute_candles", *args, **kwargs)


def _candidate_rows(daily, today, *, coverage_slot=None, balanced=False, owner_price_priority=False):
    if balanced is not False and (balanced is not True or coverage_slot is None):
        raise ValueError('balanced requires bounded coverage')
    rows = [r for r in daily["rows"] if isinstance(r, dict) and
            isinstance(r.get("date"), str) and r["date"] < today and
            isinstance(r.get("symbol"), str) and r["symbol"].isdigit() and
            len(r["symbol"]) in (4, 5, 6) and _finite(r.get("volume"))]
    if not rows:
        return [], []
    latest = max(r["date"] for r in rows)
    # Stronger live-signal safety: never use Thursday's candidate snapshot
    # on a normal Monday if the Friday official close failed to publish.
    # Without an independently verified exchange holiday calendar, block
    # on special holidays rather than silently using an older session.
    expected = datetime.fromisoformat(today).date() - timedelta(days=1)
    from v108.standing_authorization import planned_closed
    while expected.weekday() >= 5 or planned_closed(expected):
        expected -= timedelta(days=1)
    if latest != expected.isoformat():
        return [], []
    prev = [r for r in rows if r["date"] == latest]
    eligible = [r for r in prev if isinstance(r.get("change"), (float, int)) and
                not isinstance(r["change"], bool) and 2 <= abs(r["change"]) <= 4 and
                r["volume"] >= 500]
    def prioritize(rows):
        # Prior close orders candidates only; it never proves current eligibility.
        # Keep unknown/high-priced rows available. No extra quote requests.
        if owner_price_priority is not True:
            return rows
        return sorted(rows, key=lambda r: (
            0 if owner_notification_price_ok(r.get("close")) else
            2 if _finite(r.get("close")) else 1))
    ranked = sorted(eligible, key=lambda r: -r["volume"])
    if coverage_slot is None:
        ranked = prioritize(ranked)
        return ranked[:5], prev
    # Candidate mode only: preserve all original top five, add at most two
    # rotating entries within the unchanged initial selection filters.
    if type(coverage_slot) is not int or not 0 <= coverage_slot <= 50:
        raise ValueError("invalid coverage slot")
    if len({r["symbol"] for r in prev}) != len(prev):
        return [], []
    if balanced:
        wide = sorted([r for r in prev if isinstance(r.get('change'), (int,float))
                       and not isinstance(r['change'], bool) and 1.5 <= abs(r['change']) <= 5
                       and r['volume'] >= 500], key=lambda r: -r['volume'])
        original = ranked[:5]
        seen = {r['symbol'] for r in original}
        ranked = original + [r for r in wide if r['symbol'] not in seen]
    ranked = prioritize(ranked)
    extras = ranked[5:]
    if not extras:
        return ranked[:5], prev
    start = (coverage_slot * 2) % len(extras)
    return ranked[:5] + [extras[(start+i) % len(extras)]
                         for i in range(min(2,len(extras)))], prev


def _index_symbol(client, config, today):
    """Prefer Fugle's officially documented TAIEX ticker IX0001.

    The previous name-search required exactly one name containing both
    「加權」and「指數」and failed for different/duplicate index names.
    Never guess from a fuzzy search. Verify date, symbol, type and exchange
    on every real call; any mismatch fails closed.
    """
    index = config.get("market_index_symbol") or "IX0001"
    if not isinstance(index, str) or index != "IX0001":
        raise ValueError("僅支援已核實的加權指數 IX0001")
    ticker = client.ticker(index)
    if (not isinstance(ticker, dict) or
            ticker.get("symbol") != index or
            ticker.get("type") != "INDEX" or
            ticker.get("exchange") != "TWSE" or
            ticker.get("date") != today):
        raise ValueError("加權指數 IX0001 資料驗證失敗（代碼、日期、類型或交易所）")
    return index


def _sector_direction(client, ticker, prev, now, diagnostics=None, clock=None, *, evidence=None):
    def note(key):
        if diagnostics is not None:
            diagnostics[key] = diagnostics.get(key, 0) + 1
    industry = ticker.get("industry")
    exchange = ticker.get("exchange")
    if not isinstance(industry, str) or industry == "00" or exchange not in ("TWSE", "TPEx"):
        note("族群無有效產業別或交易所")
        return 0
    group = client.tickers(industry=industry, exchange=exchange)
    if group.get("date") != now.date().isoformat() or not isinstance(group.get("data"), list):
        note("同產業清單日期或格式不符")
        return 0
    members = set(r.get("symbol") for r in group["data"] if isinstance(r, dict))
    peers = [r for r in prev if r["symbol"] != ticker["symbol"] and r["symbol"] in members]
    peers.sort(key=lambda x: -x["volume"])
    peers = peers[:2]
    if len(peers) < 2:
        note("可比較的前日同產業股票不足兩檔")
        return 0
    directions = []
    for r in peers:
        q = client.quote(r["symbol"])
        # Use receipt-time, not the timestamp frozen at scan start.
        checked_at = (clock or (lambda: datetime.now(TW)))().astimezone(TW)
        if not _valid_quote(q, r["symbol"], checked_at):
            note("同業即時行情未通過驗證")
            return 0
        directions.append(_direction(q))
        if evidence is not None:
            evidence.append((r["symbol"], q))
    if directions[0] and directions[0] == directions[1]:
        return directions[0]
    note("同業漲跌方向不一致或平盤")
    return 0


def scan_real(config, client=None, now=None, daily=None, diagnostics=None, clock=None, *, coverage_slot=None, balanced=False, m1_research=False, owner_price_priority=False):
    """Return only research judgments, with optional aggregate rejection counts.

    Diagnostics are anonymized counts by gate, not raw quote or per-stock data.
    The optional object never changes the qualification rules or sends signals.
    """
    def mark(reason, amount=1):
        if diagnostics is not None:
            diagnostics[reason] = diagnostics.get(reason, 0) + amount
    now = (now or datetime.now(TW)).astimezone(TW)
    # The scan may make dozens of serial API calls. A single start-time
    # makes later fresh trades look like future data. Use real receipt time
    # for each response. Tests may inject a deterministic clock.
    check_clock = clock or (lambda: datetime.now(TW))
    if now.weekday() > 4 or not time(9, 7) <= now.time() <= time(13, 20):
        return [], "盤外或首根K與突破回踩尚未完成"
    if os.getenv("FUGLE_PRIVATE_USE_CONFIRMED") != "YES":
        return [], "尚未確認 Fugle 私人使用權限"
    if not config.get("broker_permission_verified"):
        return [], "尚未核實券商個人現股當沖雙向交易資格"
    if balanced is not False and (balanced is not True or coverage_slot is None):
        raise ValueError('balanced requires bounded coverage')
    client = client or FugleClient()
    if coverage_slot is not None:
        client = _CoverageBudget(client)
    daily = daily if daily is not None else (_get_daily_candidate() if coverage_slot is not None else _get_daily())
    picks, prev = _candidate_rows(daily, now.date().isoformat(), coverage_slot=coverage_slot, balanced=balanced, owner_price_priority=owner_price_priority)
    if coverage_slot is not None:
        client.capture_daily(daily,picks)
    if not picks:
        mark("盤後候選缺失或過期")
        return [], "前交易日公開盤後初篩資料缺失或逾期"
    mark("盤後初篩候選數", len(picks))
    if owner_price_priority is True:
        mark("預算內昨收候選數", sum(owner_notification_price_ok(p.get("close")) for p in picks))
    today = now.date().isoformat()
    index = _index_symbol(client, config, today)
    mquote = client.quote(index)
    index_checked_at = check_clock().astimezone(TW)
    if not _valid_quote(mquote, index, index_checked_at, expected_type="INDEX") or not _direction(mquote):
        mark("大盤即時報價或方向未確認", len(picks))
        return [], "無法驗證當日即時大盤方向"
    results = []
    for position, p in enumerate(picks):
        if coverage_slot is not None and position >= 5:
            # Extra coverage must never postpone dispatch of an already
            # qualified original candidate (or a first qualifying extra).
            # The 60s start guard is not a hard network deadline.
            extra_now = check_clock().astimezone(TW)
            if (any(s.get("owner_price_ok") is True for s in results)
                    if owner_price_priority is True else bool(results)):
                mark("覆蓋研究優先保留已有訊號")
                break
            if (extra_now < now or extra_now - now > timedelta(seconds=60)
                    or extra_now.date() != now.date()
                    or not time(9, 7) <= extra_now.time() <= time(13, 20)):
                mark("覆蓋研究額外掃描時間不足")
                break
            # Reserve room for the six normal requests plus one index refresh.
            if client.calls + 7 > client.LIMIT:
                mark("覆蓋研究額外掃描額度不足")
                break
        if coverage_slot is not None and client.calls >= client.LIMIT:
            mark("覆蓋研究請求額度已用盡")
            break
        symbol = p["symbol"]
        try:
            ticker = client.ticker(symbol)
            if (ticker.get("symbol") != symbol or ticker.get("type") != "EQUITY" or
                ticker.get("date") != today or ticker.get("securityStatus") != "NORMAL" or
                ticker.get("isDisposition") is True or ticker.get("matchingInterval") not in (0, None)):
                mark("個股狀態或交易資格元資料未通過")
                continue
            # canDayTrade=True denotes bidirectional stock eligibility; broker permission is a separate gate.
            buy_ok = ticker.get("canDayTrade") is True or ticker.get("canBuyDayTrade") is True
            short_ok = ticker.get("canDayTrade") is True and config.get("broker_sell_first_verified") is True
            peer_evidence = [] if coverage_slot is not None else None
            peer_dir = _sector_direction(client, ticker, prev, now, diagnostics=diagnostics,
                                         clock=check_clock, evidence=peer_evidence)
            # The existing strategy cannot pass with unverified sector direction.
            # In the explicit candidate mode, skip those two redundant requests.
            # Default production call path remains unchanged.
            if coverage_slot is not None and peer_dir == 0:
                mark("族群方向未得到驗證")
                mark("覆蓋研究節省行情請求", 2)
                continue
            q = client.quote(symbol)
            if coverage_slot is not None:
                received = check_clock().astimezone(TW)
                if not _valid_quote(q, symbol, received):
                    mark("個股即時報價不完整或過期")
                    mark("個股報價原因：" + _quote_rejection_reason(q, symbol, received))
                    mark("覆蓋研究節省行情請求")
                    continue
            bars = client.minute_candles(symbol)
            # Re-evaluate at the end of the series of network requests:
            # quote may be stale by the time K bars have been obtained.
            checked_at = check_clock().astimezone(TW)
            if not _valid_quote(q, symbol, checked_at):
                mark("個股即時報價不完整或過期")
                mark("個股報價原因：" + _quote_rejection_reason(q, symbol, checked_at))
                continue
            if peer_dir == 0:
                mark("族群方向未得到驗證")
                continue
            if bars.get("timeframe") not in ("1", 1):
                mark("分鐘K資料格式不符合")
                continue
            if coverage_slot is not None:
                # Revalidate ORIGINAL timestamps at the final decision.
                # Refresh only a stale index, once per candidate, within
                # the hard round cap. Never replace peers by direction.
                if not _valid_quote(mquote, index, checked_at, expected_type="INDEX"):
                    mquote = client.quote(index)
                    checked_at = check_clock().astimezone(TW)
                    mark("覆蓋研究大盤重新驗證")
                if (not _valid_quote(mquote, index, checked_at, expected_type="INDEX")
                        or not _direction(mquote)):
                    mark("覆蓋研究大盤最終驗證失敗")
                    continue
                if (len(peer_evidence) != 2
                        or any(not _valid_quote(pq, ps, checked_at)
                               for ps, pq in peer_evidence)):
                    mark("覆蓋研究同業最終驗證失敗")
                    continue
                if not _valid_quote(q, symbol, checked_at):
                    mark("個股即時報價不完整或過期")
                    continue
                if (checked_at.date().isoformat() != today
                        or not time(9, 7) <= checked_at.time() <= time(13, 20)):
                    mark("覆蓋研究已離開掃描時段")
                    break
            context = {
                "trading_date": today, "is_trade_day": True,
                "verified_at": checked_at.isoformat(),
                "source": "Fugle intraday INDEX and industry peer quotes",
                "eligibility_source": "Fugle intraday ticker + personally verified brokerage eligibility",
                "market_direction": _direction(mquote),
                "sector_directions": {symbol: peer_dir},
                "eligibility": {symbol: {"date": today, "buy_then_sell": buy_ok, "sell_then_buy": short_ok}},
                "licensed_private_use": True, "sample": False,
            }
            if m1_research is True:
                from v108.m1_patterns import probe
                for label, count in probe(symbol,q,bars,context,checked_at).items():
                    mark(label,count)
            outcome = (evaluate_balanced_candidate if balanced else evaluate)(symbol, q, bars, p["volume"], context, checked_at)
            directions = {"BALANCED_LONG_PREVIEW": "LONG_CONDITIONS", "BALANCED_SHORT_PREVIEW": "SHORT_CONDITIONS"} if balanced else {"LONG_CONDITIONS": "LONG_CONDITIONS", "SHORT_CONDITIONS": "SHORT_CONDITIONS"}
            if outcome["direction"] in directions:
                # Keep the research result even when too expensive to notify.
                # Only an in-memory boolean leaves the verified quote; no price.
                owner_price_ok = owner_notification_price_ok(q.get("closePrice"))
                if not owner_price_ok:
                    mark("符合策略但超過個人推播股價上限")
                results.append({"symbol": symbol, "direction": directions[outcome["direction"]],
                                "at": checked_at.isoformat(), "reason": "經核實五分鐘K、量能、VWAP、突破回踩及大盤族群",
                                "checks": outcome["checks"], "sample": False,
                                "owner_price_ok": owner_price_ok,
                                **({"strategy_profile": "B"} if balanced else {})})
                mark("完整多空條件通過")
            else:
                mark("五分鐘策略或當沖資格條件未全數通過")
                checks = outcome.get("checks")
                if isinstance(checks, dict) and checks:
                    # Several failed checks can coexist for one stock; the
                    # totals here must NOT be interpreted as unique stocks.
                    for key, display_name in STRATEGY_DIAGNOSTIC_NAMES.items():
                        if checks.get(key) is False:
                            mark("策略未通過：" + display_name)
                else:
                    reason = outcome.get("reason")
                    label = (reason if reason in STRATEGY_PRECHECK_REASONS
                             else "策略前置驗證未通過（未分類）")
                    mark("策略前置：" + label)
        except (KeyError, ValueError, TypeError, RuntimeError):
            mark("資料欄位或行情 API 異常")
            continue   # no incomplete or unverified signal
    return results, "真實行情條件掃描完成；候選不代表可成交"

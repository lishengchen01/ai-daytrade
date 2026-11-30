"""Public, delayed official TWSE/TPEx daily quote collection (NO Fugle key).

Fail closed: a GitHub Actions green check must never publish empty, failed or
incoherent market dates as a "successful" public data update.
"""
import datetime
import json
import urllib.request
import urllib.parse
import time
import os
import tempfile
from pathlib import Path

SOURCES = [
    ("上市", "https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_ALL"),
    ("上櫃", "https://www.tpex.org.tw/openapi/v1/tpex_mainboard_daily_close_quotes"),
]
TW = datetime.timezone(datetime.timedelta(hours=8))
MAX_AGE_DAYS = 4


def num(value):
    return float(str(value).replace(",", ""))


def parse_date(value):
    s = str(value).replace("/", "").replace("-", "")
    y = int(s[:-4])
    return datetime.date(
        y + 1911 if y < 1911 else y,
        int(s[-4:-2]), int(s[-2:]),
    ).isoformat()


def pick(row, *keys):
    for key in keys:
        if key in row:
            return row[key]
    raise KeyError(keys)


def parse(row, market):
    symbol = str(pick(row, "Code", "SecuritiesCompanyCode"))
    name = pick(row, "Name", "CompanyName", "SecuritiesCompanyName")
    close = num(pick(row, "ClosingPrice", "Close"))
    change = num(pick(row, "Change", "ChangePrice"))
    volume = num(pick(row, "TradeVolume", "TradingShares", "TradingVolume"))
    day = parse_date(pick(row, "Date", "TradeDate"))
    if len(symbol) != 4 or not symbol.isdigit() or close <= 0 or close - change <= 0 or volume < 0:
        return None
    return dict(symbol=symbol, name=name, market=market, date=day,
                close=close, change=change / (close - change) * 100,
                volume=volume / 1000)


def validate_release(rows, sources, *, today=None):
    """Raises before any quotes.json or GitHub Pages artifact is published."""
    today = today or datetime.datetime.now(TW).date()
    if len(sources) != len(SOURCES) or any(
        source.get("ok") is not True or source.get("count", 0) < 1
        for source in sources
    ):
        raise ValueError("上市或上櫃公開報價擷取失敗，不發布新的 quotes.json")
    if not rows:
        raise ValueError("公開報價無資料，不發布")
    dates_by_market = {}
    for market, _ in SOURCES:
        dates = {r["date"] for r in rows if r["market"] == market}
        if len(dates) != 1:
            raise ValueError("公開來源同市場交易日不一致，不發布")
        dates_by_market[market] = dates.pop()
    if len(set(dates_by_market.values())) != 1:
        raise ValueError("上市與上櫃交易日不一致，不發布")
    date = datetime.date.fromisoformat(next(iter(dates_by_market.values())))
    age = (today - date).days
    if not 0 <= age <= MAX_AGE_DAYS:
        raise ValueError("公開盤後資料日期超前或過舊，不發布")
    return date.isoformat()


def collect_once():
    """Fresh request to each official public source; log dates without rows."""
    rows, status = [], []
    for market, url in SOURCES:
        try:
            parts = urllib.parse.urlsplit(url)
            query = urllib.parse.parse_qsl(parts.query, keep_blank_values=True)
            query.append(("_daytrade_ts", str(time.time_ns())))
            fresh_url = urllib.parse.urlunsplit(parts._replace(
                query=urllib.parse.urlencode(query)))
            request = urllib.request.Request(fresh_url, headers={
                "User-Agent": "Daytrade research dashboard",
                "Cache-Control": "no-cache", "Pragma": "no-cache"})
            with urllib.request.urlopen(request, timeout=30) as response:
                data = json.load(response)
            if not isinstance(data, list):
                raise ValueError("資料來源格式不是列表")
            valid = []
            for row in data:
                try:
                    item = parse(row, market)
                    if item:
                        valid.append(item)
                except (ValueError, KeyError, TypeError):
                    pass
            if not valid:
                raise ValueError("資料來源沒有任何可解析行情")
            rows += valid
            status.append(dict(market=market, ok=True,
                               count=len(valid), url=url))
            print("PUBLIC SOURCE", market, "rows", len(valid),
                  "dates", sorted({item["date"] for item in valid}), flush=True)
        except Exception as exc:
            status.append(dict(market=market, ok=False, count=0, url=url))
            print("PUBLIC SOURCE ERROR", market, type(exc).__name__, flush=True)
    latest = validate_release(rows, status)
    return latest, {
        "fetched": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "sources": status, "rows": rows,
    }


def write_atomic(payload, path=Path("quotes.json")):
    path = Path(path)
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8",
                dir=path.parent, prefix=".quotes-", suffix=".tmp",
                delete=False) as out:
            tmp = Path(out.name)
            json.dump(payload, out, ensure_ascii=False, allow_nan=False)
            out.flush()
            os.fsync(out.fileno())
        os.replace(tmp, path)
    finally:
        if tmp is not None and tmp.exists():
            tmp.unlink()


def main(*, attempts=1, delays=(60, 180), sleeper=time.sleep):
    """Retry only public retrieval/validation; never write a rejected payload."""
    if not isinstance(attempts, int) or not 1 <= attempts <= 3:
        raise ValueError("attempts must be 1–3")
    if len(delays) < attempts - 1 or any(
            not isinstance(d, (int, float)) or not 0 <= d <= 180
            for d in delays[:attempts - 1]):
        raise ValueError("invalid retry delays")
    for attempt in range(attempts):
        print("PUBLIC QUOTES ATTEMPT", attempt + 1, "/", attempts, flush=True)
        try:
            latest, payload = collect_once()
        except (ValueError, OSError) as exc:
            print("PUBLIC QUOTES REJECTED", str(exc), flush=True)
            if attempt + 1 == attempts:
                raise
            sleeper(delays[attempt])
            continue
        write_atomic(payload)
        print("VALIDATED PUBLIC QUOTES", latest, "rows", len(payload["rows"]),
              "sources", [(s["market"], s["count"]) for s in payload["sources"]])
        return latest


if __name__ == "__main__":
    main(attempts=3)

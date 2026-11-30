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
import csv
import io
import math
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


# Government open data dataset 11549, official distribution URL:
# https://data.gov.tw/dataset/11549 (Open Government Data License v1.0).
# Do not scrape unrelated TWSE website tables or relabel old dates.
TWSE_OPEN_CSV = "https://www.twse.com.tw/exchangeReport/STOCK_DAY_ALL?response=open_data"


def market_date(rows, market):
    dates = {row["date"] for row in rows if row["market"] == market}
    if len(dates) != 1:
        raise ValueError("公開來源同市場交易日不一致或缺失")
    return dates.pop()


def csv_listed_rows(raw, expected_date, primary_count):
    """Only documented open-data CSV headers; reject partial or wrong-day feeds."""
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError("上市備援CSV空白")
    reader = csv.DictReader(io.StringIO(raw.lstrip("\ufeff"), newline=""))
    required = {"日期", "證券代號", "證券名稱", "收盤價", "漲跌價差", "成交股數"}
    fields = reader.fieldnames or []
    if len(fields) != len(set(fields)) or not required.issubset(fields):
        raise ValueError("上市備援CSV欄位不符")
    result, symbols, dated = [], set(), set()
    for row in reader:
        if not any(row.values()):
            continue
        if None in row or any(row.get(k) is None for k in required):
            raise ValueError("上市備援CSV列格式不符")
        symbol = row["證券代號"].strip()
        if len(symbol) != 4 or not symbol.isdigit():
            continue
        # Validate source date before excluding stocks with no valid closing price.
        day = parse_date(row["日期"].strip())
        dated.add(day)
        if symbol in symbols:
            raise ValueError("上市備援CSV代號重複")
        symbols.add(symbol)
        try:
            item = parse({"Code": symbol, "Name": row["證券名稱"].strip(),
                          "ClosingPrice": row["收盤價"].strip(),
                          "Change": row["漲跌價差"].strip(),
                          "TradeVolume": row["成交股數"].strip(),
                          "Date": day}, "上市")
        except (ValueError, KeyError, TypeError):
            # The existing primary parser also excludes unparseable rows.
            continue
        if item and item["name"] and all(math.isfinite(item[k])
                for k in ("close", "change", "volume")):
            result.append(item)
    if dated != {expected_date}:
        raise ValueError("上市備援CSV交易日不符")
    # Coverage is relative to the already valid primary market (not a hardcoded
    # universe); legitimate market changes may fail closed and require review.
    if primary_count < 1 or len(result) * 10 < primary_count * 9:
        raise ValueError("上市備援CSV筆數不足")
    return result


def fetch_listed_backup(expected_date, primary_count):
    url = TWSE_OPEN_CSV + "&_daytrade_ts=" + str(time.time_ns())
    request = urllib.request.Request(url, headers={
        "User-Agent": "Daytrade research dashboard",
        "Cache-Control": "no-cache", "Pragma": "no-cache"})
    with urllib.request.urlopen(request, timeout=30) as response:
        raw = response.read(8_000_001)
    if len(raw) > 8_000_000:
        raise ValueError("上市備援CSV超過大小限制")
    return csv_listed_rows(raw.decode("utf-8-sig"), expected_date, primary_count)


def recover_listed_date(rows, status):
    """Replace a stale listed market only when both primary markets are valid."""
    if len(status) != 2 or any(s.get("ok") is not True for s in status):
        return rows, status
    listed_day, otc_day = market_date(rows, "上市"), market_date(rows, "上櫃")
    if listed_day >= otc_day:
        return rows, status
    # The OTC day must itself be plausible. No fallback for a future day.
    age = (datetime.datetime.now(TW).date() - datetime.date.fromisoformat(otc_day)).days
    if not 0 <= age <= MAX_AGE_DAYS:
        raise ValueError("上櫃日期超前或過舊，不啟用備援")
    listed = [r for r in rows if r["market"] == "上市"]
    print("PUBLIC BACKUP CHECK", "上市", "expected", otc_day,
          "primary", listed_day, flush=True)
    backup = fetch_listed_backup(otc_day, len(listed))
    print("PUBLIC BACKUP SOURCE", "上市", "rows", len(backup),
          "dates", sorted({r["date"] for r in backup}), flush=True)
    replaced = backup + [r for r in rows if r["market"] == "上櫃"]
    sources = [dict(s, url=TWSE_OPEN_CSV, count=len(backup))
               if s["market"] == "上市" else s for s in status]
    return replaced, sources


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
    rows, status = recover_listed_date(rows, status)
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

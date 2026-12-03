"""Server-side Fugle market data client; NEVER use in public browser JS."""
import json
import os
import re
import time
from collections import deque
import urllib.error
import urllib.parse
import urllib.request


class MarketDataError(RuntimeError):
    pass


class FugleClient:
    BASE = "https://api.fugle.tw/marketdata/v1.0/stock/"
    # Conservative per-process cap below Fugle basic-tier limit of 60/min.
    REQUEST_LIMIT = 45
    WINDOW_SECONDS = 60

    def __init__(self, key=None, transport=None):
        self.key = key or os.getenv("FUGLE_API_KEY")
        if not self.key:
            raise MarketDataError("FUGLE_API_KEY 未設定；不會執行真實行情請求")
        self._request_times = deque()
        self.requests_made = 0
        self._native_transport = transport is None
        self._rolling_peak = 0
        self._budget_denials = 0
        self._urlopen_calls = 0
        self._http_failures = 0
        self._max_call_ms = 0
        self.transport = transport or self._http

    def request_metrics(self):
        """Lifetime local counters only; never claim provider/account quota.
        A custom transport has no native HTTP measurement coverage.
        """
        if not self._native_transport:
            return None
        return dict(reservations=self.requests_made, rolling_peak=self._rolling_peak,
                    budget_denials=self._budget_denials, urlopen_calls=self._urlopen_calls,
                    http_failures=self._http_failures, max_call_ms=self._max_call_ms)

    def _http(self, path):
        # Fail closed, never sleep or burst past the per-process safety budget.
        # Each independent client has its own counter; only run one local
        # API scan process with this key to respect the account-wide quota.
        now = time.monotonic()
        while self._request_times and now - self._request_times[0] >= self.WINDOW_SECONDS:
            self._request_times.popleft()
        if len(self._request_times) >= self.REQUEST_LIMIT:
            self._budget_denials += 1
            raise MarketDataError("Fugle REST 安全預算已達上限，停止本次掃描")
        self._request_times.append(now)
        self.requests_made += 1
        self._rolling_peak = max(self._rolling_peak, len(self._request_times))
        req = urllib.request.Request(
            urllib.parse.urljoin(self.BASE, path),
            headers={"X-API-KEY": self.key, "Accept": "application/json",
                     "User-Agent": "PersonalDaytradeResearch/1.07"}
        )
        started = time.monotonic()
        self._urlopen_calls += 1
        success = False
        try:
            with urllib.request.urlopen(req, timeout=10) as response:
                result = json.load(response)
                success = True
                return result
        except urllib.error.HTTPError as exc:
            if exc.code == 429:
                raise MarketDataError("Fugle API 達到速率限制（429）") from exc
            raise MarketDataError("Fugle API HTTP " + str(exc.code)) from exc
        except (urllib.error.URLError, TimeoutError) as exc:
            raise MarketDataError("Fugle 行情連線失敗") from exc
        finally:
            if not success:
                self._http_failures += 1
            self._max_call_ms = max(self._max_call_ms, int(max(0, time.monotonic()-started)*1000))

    @staticmethod
    def _symbol(symbol):
        if not re.fullmatch(r"(?:[0-9]{4,6}[A-Z]?|IX[0-9]{4,6})", symbol):
            raise MarketDataError("股票代碼不合法")
        return symbol

    def ticker(self, symbol):
        """Fugle trading eligibility/industry flags. Must also verify broker permissions."""
        return self.transport("intraday/ticker/" + self._symbol(symbol))

    def tickers(self, *, industry, exchange="TWSE"):
        if not re.fullmatch(r"[0-9]{2}", industry):
            raise MarketDataError("invalid industry")
        return self.transport("intraday/tickers?type=EQUITY&exchange="
                              + exchange + "&industry=" + industry + "&isNormal=true")

    def quote(self, symbol):
        return self.transport("intraday/quote/" + self._symbol(symbol))

    def minute_candles(self, symbol):
        return self.transport("intraday/candles/" + self._symbol(symbol)
                              + "?timeframe=1&sort=asc")

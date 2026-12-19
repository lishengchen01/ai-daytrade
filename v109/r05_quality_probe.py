"""R05 owner-only Windows quality preflight. No installation, orders, push,
scheduler changes, raw quote persistence or strategy performance claims.
Default: local diagnosis only. Explicit opt-in: two historical requests.
"""
import argparse
import base64
import ctypes
from ctypes import wintypes
from contextlib import contextmanager
from datetime import datetime, time, timedelta, timezone
import json
import math
from pathlib import Path
import sys
import time as clock
import urllib.request
import urllib.parse
import urllib.error

TW = timezone(timedelta(hours=8))
DAY = "2026-12-18"
SYMBOLS = ("1101", "1216")
N = 260
MAX_BYTES = 2_000_000
SECRET = Path.home() / ".ai-daytrade-private" / "fugle-key-v108.dpapi"
BASE = "https://api.fugle.tw/marketdata/v1.0/stock/historical/candles/"


class Blocked(Exception):
    pass


@contextmanager
def scanner_guard():
    if sys.platform != "win32":
        raise Blocked("WINDOWS_REQUIRED")
    win = ctypes.WinDLL("kernel32", use_last_error=True)
    win.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    win.CreateMutexW.restype = wintypes.HANDLE
    win.CloseHandle.argtypes = [wintypes.HANDLE]
    win.CloseHandle.restype = wintypes.BOOL
    ctypes.set_last_error(0)
    handle = win.CreateMutexW(None, False, "Local\\AI_Daytrade_V108_Shadow")
    error = ctypes.get_last_error()
    if not handle:
        raise Blocked("SCANNER_GUARD_UNAVAILABLE")
    try:
        if error == 183:
            raise Blocked("SCANNER_BUSY")
        yield
    finally:
        win.CloseHandle(handle)


def off_hours(now):
    t = now.astimezone(TW)
    return t.weekday() >= 5 or not time(8, 30) <= t.time() < time(19)


def secret_present():
    return SECRET.is_file() and not SECRET.is_symlink() and 0 < SECRET.stat().st_size <= 65536


class Blob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_ubyte))]


def read_key():
    # Same user-scoped DPAPI read as v108/key_store.py. No writes or key display.
    if not secret_present():
        raise Blocked("LOCAL_KEY_UNAVAILABLE")
    with SECRET.open("rb") as f:
        protected = base64.b64decode(f.read(65537), validate=True)
    if not protected or len(protected) > 65536:
        raise Blocked("LOCAL_KEY_INVALID")
    src = (ctypes.c_ubyte * len(protected)).from_buffer_copy(protected)
    blob = Blob(len(protected), ctypes.cast(src, ctypes.POINTER(ctypes.c_ubyte)))
    dest = Blob()
    crypt = ctypes.WinDLL("crypt32", use_last_error=True)
    fn = crypt.CryptUnprotectData
    fn.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.POINTER(Blob),
                   ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
    fn.restype = wintypes.BOOL
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree.restype = ctypes.c_void_p
    if not fn(ctypes.byref(blob), None, None, None, None, 1, ctypes.byref(dest)):
        raise Blocked("LOCAL_KEY_UNAVAILABLE")
    try:
        key = ctypes.string_at(dest.pbData, dest.cbData).decode("utf-8")
    finally:
        ctypes.memset(dest.pbData, 0, dest.cbData)
        kernel.LocalFree(ctypes.cast(dest.pbData, ctypes.c_void_p))
    if len(key) < 12 or not key.isascii() or any(c in key for c in "\r\n"):
        raise Blocked("LOCAL_KEY_INVALID")
    return key


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **kw):
        raise Blocked("REDIRECT_STOPPED")


def fetch(symbol, key):
    if symbol not in SYMBOLS:
        raise Blocked("UNPLANNED_REQUEST")
    params = dict(**{"from": DAY, "to": DAY}, timeframe="1", sort="asc",
                  fields="open,high,low,close,volume,average")
    req = urllib.request.Request(BASE + symbol + "?" + urllib.parse.urlencode(params),
                                 headers={"X-API-KEY": key, "Accept": "application/json"})
    # No credential forwarding to a redirect or environment proxy.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    try:
        with opener.open(req, timeout=12) as response:
            raw = response.read(MAX_BYTES + 1)
            if len(raw) > MAX_BYTES:
                raise Blocked("RESPONSE_TOO_LARGE")
            return json.loads(raw)
    except urllib.error.HTTPError as exc:
        raise Blocked("HTTP_" + str(exc.code)) from None


def quality(payload, symbol):
    if (not isinstance(payload, dict) or payload.get("sample") or payload.get("symbol") != symbol
            or payload.get("exchange") != "TWSE" or payload.get("type") not in (None, "EQUITY")
            or str(payload.get("timeframe")) != "1" or payload.get("sort") != "asc"
            or payload.get("adjusted") is True or not isinstance(payload.get("data"), list)):
        return dict(usable=False, observed=0, missing=N, invalid=1)
    seen = set()
    invalid = 0
    prev = None
    for row in payload["data"]:
        try:
            t = datetime.fromisoformat(row["date"])
            if t.utcoffset() is None:
                raise ValueError()
            t = t.astimezone(TW)
            if (t.date().isoformat() != DAY or t.second or t.microsecond
                    or not (time(9) <= t.time() < time(13,25) or t.time() == time(13,30))
                    or (prev is not None and t <= prev)):
                raise ValueError()
            prev = t
            o,h,l,c,v = (row[k] for k in ("open","high","low","close","volume"))
            if (not all(type(x) in (int,float) and math.isfinite(x) for x in (o,h,l,c,v))
                    or not 0 < l <= min(o,c) <= max(o,c) <= h
                    or not v > 0 or not float(v).is_integer()):
                raise ValueError()
            if t.time() < time(13,20):
                seen.add(t)
        except (ValueError, TypeError, KeyError, OverflowError, AttributeError):
            invalid += 1
    return dict(usable=len(seen)==N and invalid==0, observed=len(seen),
                missing=N-len(seen), invalid=invalid)


def run(probe, confirmed, *, now=lambda: datetime.now(TW), guard=scanner_guard,
        present=secret_present, key_reader=read_key, request=fetch, sleep=clock.sleep):
    result = dict(status="BLOCKED", source="Fugle authenticated local quality probe",
                  date=DAY, expected_symbol_days=2, expected_bars=520,
                  requests_attempted=0, usable_symbol_days=0, observed_bars=0,
                  missing_bars=None, invalid_rows=0, raw_saved=False,
                  strategy_evaluated=False, deploy_allowed=False)
    stage = "local_diagnosis"
    try:
        if probe and not confirmed:
            raise Blocked("EXPLICIT_CONFIRMATION_REQUIRED")
        if probe and not off_hours(now()):
            raise Blocked("OUTSIDE_ALLOWED_WINDOW")
        with guard():
            if not present():
                raise Blocked("LOCAL_KEY_UNAVAILABLE")
            if not probe:
                result["status"] = "DIAGNOSIS_READY"
                return result
            stage = "cooldown"
            sleep(60)
            if not off_hours(now()):
                raise Blocked("OUTSIDE_ALLOWED_WINDOW")
            stage = "protected_key"
            key = key_reader()
            stage = "historical_requests"
            for i, symbol in enumerate(SYMBOLS):
                if i:
                    sleep(2.1)
                if not off_hours(now()):
                    raise Blocked("OUTSIDE_ALLOWED_WINDOW")
                result["requests_attempted"] += 1
                data = request(symbol, key)
                q = quality(data, symbol)
                del data
                result["usable_symbol_days"] += int(q["usable"])
                result["observed_bars"] += q["observed"]
                result["invalid_rows"] += q["invalid"]
            del key
            result["missing_bars"] = result["expected_bars"] - result["observed_bars"]
            result["status"] = ("QUALITY_ONLY_COMPLETE" if result["usable_symbol_days"] == 2
                                else "QUALITY_INCOMPLETE")
    except Blocked as exc:
        result["reason"] = str(exc)
    except Exception:
        result["reason"] = "FAILED_AT_" + stage.upper()
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--probe", action="store_true",
                   help="2 private research requests; default only checks local readiness")
    p.add_argument("--confirm-personal-use-and-other-clients-idle", action="store_true",
                   help="confirm authorized personal use and that other API clients are idle")
    args = p.parse_args()
    r = run(args.probe, args.confirm_personal_use_and_other_clients_idle)
    print(json.dumps(r, ensure_ascii=True, allow_nan=False))
    return 0 if r["status"] in ("DIAGNOSIS_READY", "QUALITY_ONLY_COMPLETE") else 2


if __name__ == "__main__":
    raise SystemExit(main())

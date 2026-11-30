"""Publish guard for public delayed TWSE/TPEx quotes only.
Fail closed before uploading the Pages artifact. Never reads private data.
"""
import argparse
from collections import Counter
from datetime import datetime, timedelta, time
import json
from pathlib import Path
import urllib.request
import unittest
import fetch_quotes as fq

PUBLIC_URL = "https://lishengchen01.github.io/ai-daytrade/quotes.json"

def snapshot_date(payload, today):
    if not isinstance(payload, dict):
        raise ValueError("Invalid public snapshot")
    rows, sources = payload.get("rows"), payload.get("sources")
    if not isinstance(rows, list) or not rows or not isinstance(sources, list):
        raise ValueError("Empty or invalid public snapshot")
    if not isinstance(payload.get("fetched"), str):
        raise ValueError("Missing fetch timestamp")
    stamp = datetime.fromisoformat(payload["fetched"].replace("Z", "+00:00"))
    if stamp.tzinfo is None:
        raise ValueError("Missing timestamp offset")
    counts = Counter(r["market"] for r in rows)
    expected = {name for name, _ in fq.SOURCES}
    if set(counts) != expected or len(sources) != len(expected):
        raise ValueError("Market coverage mismatch")
    if {s.get("market") for s in sources} != expected or any(
        s.get("count") != counts[s["market"]] for s in sources
    ):
        raise ValueError("Market row counts mismatch")
    return fq.validate_release(rows, sources, today=today)

def minimum_day(now, mode):
    # Conservative weekday floor, NOT an official holiday calendar.
    # A holiday may block a release; never invent a trading date.
    day = now.date()
    if mode != "daily" or now.time() < time(16, 30):
        day -= timedelta(days=1)
    while day.weekday() >= 5:
        day -= timedelta(days=1)
    return day.isoformat()

def validate_publish(candidate, previous, now, mode):
    date = snapshot_date(candidate, now.date())
    if date < minimum_day(now, mode):
        raise ValueError("New public quotes do not meet weekday freshness floor")
    if previous == {"fetched": None, "sources": [], "rows": []}:
        return date  # known empty placeholder; only a fresh candidate may replace it
    if not isinstance(previous, dict) or not isinstance(previous.get("rows"), list) or not previous["rows"]:
        raise ValueError("Unrecognized published snapshot; stop")
    latest = max(r["date"] for r in previous["rows"])
    old = snapshot_date(previous, datetime.fromisoformat(latest).date())
    if old > now.date().isoformat() or date < old:
        raise ValueError("Refuse to roll back the published trading date")
    return date

def main(mode):
    now = datetime.now(fq.TW)
    with urllib.request.urlopen(urllib.request.Request(
        PUBLIC_URL + "?publish_guard=" + str(now.timestamp()),
        headers={"Cache-Control": "no-cache", "Pragma": "no-cache",
                 "User-Agent": "Daytrade-public-release-guard"}), timeout=30) as response:
        previous = json.load(response)
    candidate = json.loads(Path("quotes.json").read_text(encoding="utf-8"))
    print("PUBLIC RELEASE DATE VERIFIED", validate_publish(candidate, previous, now, mode))

class GuardTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 11, 30, 15, tzinfo=fq.TW)
    def sample(self, date):
        return {"fetched": date+"T12:00:00+08:00",
                "sources": [{"market": m,"ok": True,"count": 1} for m,_ in fq.SOURCES],
                "rows": [{"market": m,"date": date} for m,_ in fq.SOURCES]}
    def test_monday_ui_friday(self):
        self.assertEqual(validate_publish(self.sample("2026-11-27"), self.sample("2026-11-26"), self.now, "ui"), "2026-11-27")
    def test_ui_reject_thursday(self):
        with self.assertRaises(ValueError):
            validate_publish(self.sample("2026-11-26"), self.sample("2026-11-26"), self.now, "ui")
    def test_no_rollback(self):
        with self.assertRaises(ValueError):
            validate_publish(self.sample("2026-11-27"), self.sample("2026-11-30"), self.now, "ui")
    def test_daily_after_close(self):
        now = self.now.replace(hour=17)
        with self.assertRaises(ValueError):
            validate_publish(self.sample("2026-11-27"), self.sample("2026-11-27"), now, "daily")
        self.assertEqual(validate_publish(self.sample("2026-11-30"), self.sample("2026-11-27"), now, "daily"), "2026-11-30")
    def test_empty_candidate(self):
        with self.assertRaises(ValueError):
            validate_publish({"fetched":None,"rows":[],"sources":[]}, self.sample("2026-11-27"), self.now, "ui")
    def test_empty_baseline_recovery(self):
        self.assertEqual(validate_publish(self.sample("2026-11-27"), {"fetched":None,"rows":[],"sources":[]}, self.now, "ui"), "2026-11-27")
    def test_partial_source(self):
        p = self.sample("2026-11-27")
        p["sources"][0]["count"] = 2
        with self.assertRaises(ValueError):
            validate_publish(p, self.sample("2026-11-27"), self.now, "ui")
    def test_mixed_dates(self):
        p = self.sample("2026-11-27")
        p["rows"][1]["date"] = "2026-11-26"
        with self.assertRaises(ValueError):
            validate_publish(p, self.sample("2026-11-27"), self.now, "ui")
    def test_invalid_previous(self):
        with self.assertRaises(ValueError):
            validate_publish(self.sample("2026-11-27"), {}, self.now, "ui")
    def test_missing_timestamp(self):
        p = self.sample("2026-11-27")
        p["fetched"] = None
        with self.assertRaises(ValueError):
            validate_publish(p, self.sample("2026-11-27"), self.now, "ui")

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("ui", "daily", "selftest"))
    args = parser.parse_args()
    if args.mode == "selftest":
        unittest.main(argv=["public_release_guard"], verbosity=2)
    else:
        main(args.mode)

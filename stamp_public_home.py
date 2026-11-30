"""Render public release metadata from the exact artifact, no private data."""
import argparse
import datetime
import json
from pathlib import Path
import unittest
from unittest.mock import patch

import fetch_quotes as fq
from public_release_guard import snapshot_date

HOME = "@@HOME_RELEASE_TW@@"
DAY = "@@PUBLIC_QUOTE_DAY@@"


def render(html, payload, now):
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("Timezone-aware release clock required")
    now = now.astimezone(fq.TW)
    if html.count(HOME) != 1 or html.count(DAY) != 1:
        raise ValueError("Release metadata placeholders missing or repeated")
    day = snapshot_date(payload, now.date())
    return html.replace(HOME, now.strftime("%Y-%m-%d %H:%M")).replace(DAY, day)


def stamp(site):
    site = Path(site)
    path = site / "index.html"
    payload = json.loads((site / "quotes.json").read_text(encoding="utf-8"))
    result = render(path.read_text(encoding="utf-8"), payload,
                    datetime.datetime.now(fq.TW))
    path.write_text(result, encoding="utf-8")
    print("PUBLIC HOME METADATA VERIFIED")


class StampTests(unittest.TestCase):
    def setUp(self):
        self.html = "首頁更新：" + HOME + "｜行情交易日：" + DAY
        self.now = datetime.datetime(2026, 11, 30, 13, 29,
                                     tzinfo=datetime.timezone.utc)
        self.payload = {
            "fetched": "2026-11-30T13:28:00+00:00",
            "sources": [{"market": m, "ok": True, "count": 1}
                        for m, _ in fq.SOURCES],
            "rows": [{"market": m, "date": "2026-11-30"}
                     for m, _ in fq.SOURCES],
        }

    def test_actual_data_day_and_taipei_time(self):
        self.assertEqual(render(self.html, self.payload, self.now),
                         "首頁更新：2026-11-30 21:29｜行情交易日：2026-11-30")

    def test_previous_date_not_relabeled(self):
        for row in self.payload["rows"]:
            row["date"] = "2026-11-27"
        self.assertIn("行情交易日：2026-11-27",
                      render(self.html, self.payload, self.now))

    def test_mixed_dates_fail(self):
        self.payload["rows"][0]["date"] = "2026-11-27"
        with self.assertRaises(ValueError):
            render(self.html, self.payload, self.now)

    def test_empty_payload_fail(self):
        with self.assertRaises(ValueError):
            render(self.html, {}, self.now)

    def test_missing_or_duplicate_markers_fail(self):
        for html in ("missing", self.html + DAY):
            with self.assertRaises(ValueError):
                render(html, self.payload, self.now)

    def test_timezone_required(self):
        with self.assertRaises(ValueError):
            render(self.html, self.payload, self.now.replace(tzinfo=None))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("target")
    args = p.parse_args()
    if args.target == "selftest":
        unittest.main(argv=["stamp_public_home"], verbosity=2)
    else:
        stamp(args.target)

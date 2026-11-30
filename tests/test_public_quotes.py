"""Deterministic offline checks: never publish bogus daily public quotes."""
import datetime
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import fetch_quotes as fq


class PublicQuotesSafetyTests(unittest.TestCase):
    def setUp(self):
        self.today = datetime.date(2026, 11, 27)
        self.rows = [
            {"symbol": "2330", "market": "上市", "date": "2026-11-26"},
            {"symbol": "6148", "market": "上櫃", "date": "2026-11-26"},
        ]
        self.status = [
            {"market": "上市", "ok": True, "count": 1},
            {"market": "上櫃", "ok": True, "count": 1},
        ]

    def test_public_roc_and_ad_dates(self):
        self.assertEqual(fq.parse_date("115/11/26"), "2026-11-26")
        self.assertEqual(fq.parse_date("2026-11-26"), "2026-11-26")

    def test_prior_day_valid_before_market_close(self):
        self.assertEqual(fq.validate_release(
            self.rows, self.status, today=self.today), "2026-11-26")

    def test_empty_and_partial_source_fail_closed(self):
        with self.assertRaises(ValueError):
            fq.validate_release([], self.status, today=self.today)
        data = [dict(x) for x in self.status]
        data[1]["ok"] = False
        with self.assertRaises(ValueError):
            fq.validate_release(self.rows, data, today=self.today)

    def test_dates_from_two_markets_must_match(self):
        mixed = [dict(x) for x in self.rows]
        mixed[1]["date"] = "2026-11-25"
        with self.assertRaises(ValueError):
            fq.validate_release(mixed, self.status, today=self.today)

    def test_future_or_stale_dates_fail_closed(self):
        for date in ("2026-11-28", "2026-11-20"):
            altered = [dict(x, date=date) for x in self.rows]
            with self.assertRaises(ValueError):
                fq.validate_release(altered, self.status, today=self.today)

    def test_failure_must_not_overwrite_existing_file(self):
        # A failed external feed must halt before replacing an already
        # published public quote file on the runner.
        class FakeResponse:
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return False
            def read(self, *args):
                return b"[]"
        with tempfile.TemporaryDirectory() as tmp:
            here = Path.cwd()
            try:
                os.chdir(tmp)
                Path("quotes.json").write_text("KNOWN_GOOD", encoding="utf-8")
                with patch.object(fq.urllib.request, "urlopen", return_value=FakeResponse()):
                    with self.assertRaises(ValueError):
                        fq.main()
                self.assertEqual(Path("quotes.json").read_text(encoding="utf-8"),
                                 "KNOWN_GOOD")
            finally:
                os.chdir(here)


    def test_retry_recovers_without_intermediate_write(self):
        payload = {"rows": self.rows, "sources": self.status}
        sleeps = []
        with patch.object(fq, "collect_once", side_effect=[
                ValueError("market dates mismatch"), ("2026-11-26", payload)]) as collect:
            with patch.object(fq, "write_atomic") as write:
                self.assertEqual(fq.main(attempts=3, sleeper=sleeps.append), "2026-11-26")
                self.assertEqual(collect.call_count, 2)
                self.assertEqual(sleeps, [60])
                write.assert_called_once_with(payload)

    def test_exhausted_retries_never_write(self):
        sleeps = []
        with patch.object(fq, "collect_once", side_effect=ValueError("mixed dates")) as collect:
            with patch.object(fq, "write_atomic") as write:
                with self.assertRaises(ValueError):
                    fq.main(attempts=3, sleeper=sleeps.append)
                self.assertEqual(collect.call_count, 3)
                self.assertEqual(sleeps, [60, 180])
                write.assert_not_called()

    def test_atomic_json_failure_preserves_previous_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "quotes.json"
            path.write_text("KNOWN_GOOD", encoding="utf-8")
            with self.assertRaises(ValueError):
                fq.write_atomic({"value": float("nan")}, path)
            self.assertEqual(path.read_text(encoding="utf-8"), "KNOWN_GOOD")
            self.assertEqual(list(Path(tmp).iterdir()), [path])

    def test_atomic_valid_json_replaces_previous_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "quotes.json"
            path.write_text("KNOWN_GOOD", encoding="utf-8")
            payload = {"rows": self.rows, "sources": self.status}
            fq.write_atomic(payload, path)
            self.assertEqual(json.loads(path.read_text(encoding="utf-8")), payload)
            self.assertEqual(list(Path(tmp).iterdir()), [path])

    def test_cache_busting_and_market_diagnostics(self):
        from unittest.mock import MagicMock
        row = {"Code":"2330", "Name":"Test", "ClosingPrice":"100",
               "Change":"1", "TradeVolume":"1000", "Date":"2026-11-26"}
        response = MagicMock()
        response.__enter__.return_value.read.return_value = json.dumps([row]).encode()
        with patch.object(fq.urllib.request, "urlopen", return_value=response) as get:
            with patch.object(fq, "validate_release", return_value="2026-11-26"):
                with patch("builtins.print") as log:
                    _, payload = fq.collect_once()
                self.assertEqual(len(payload["rows"]), 2)
                self.assertEqual(get.call_count, 2)
                for call in get.call_args_list:
                    req = call.args[0]
                    self.assertIn("_daytrade_ts=", req.full_url)
                    self.assertEqual(req.get_header("Cache-control"), "no-cache")
                self.assertEqual(sum(c.args[0] == "PUBLIC SOURCE" for c in log.call_args_list), 2)

    def test_bad_retry_configuration_rejected(self):
        for attempts in (0, 4):
            with self.assertRaises(ValueError):
                fq.main(attempts=attempts)
        with self.assertRaises(ValueError):
            fq.main(attempts=3, delays=(1,))


if __name__ == "__main__":
    unittest.main()

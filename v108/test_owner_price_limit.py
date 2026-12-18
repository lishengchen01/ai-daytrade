"""Offline regression for the owner's inclusive TWD 100 notification limit."""
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch, Mock

from v1071.audit_live import audit_once
from v1071.scanner import owner_notification_price_ok
from v108.local_dispatch import dispatch_from_private_audit
from v108.signal_bridge import prepare_private_push_payloads, REQUIRED_CHECKS, BALANCED_CHECKS
from v109.test_scanner_coverage_candidate import FakeClient, AffordableMixin, NOW, DAILY


class OwnerPriceLimitTests(unittest.TestCase):
    def test_inclusive_limit_and_invalid_values(self):
        for price in (0.01, 99.99, 100, 100.0):
            self.assertTrue(owner_notification_price_ok(price), price)
        for price in (100.01, 100.1, 101, 1605, 0, -1, True, False,
                      None, "99", float("inf"), float("-inf"), float("nan"), {}, []):
            self.assertFalse(owner_notification_price_ok(price), repr(price))

    def test_real_scanner_research_retained_both_directions_and_profiles(self):
        for d in (1, -1):
            for balanced in (False, True):
                for price, allowed in ((99., True), (100., True), (101., False)):
                    with self.subTest(direction=d, balanced=balanced, price=price):
                        class PriceFixture(AffordableMixin, FakeClient):
                            price_factor = price / (106 if d == 1 else 94)
                            def quote(self, s):
                                q = super().quote(s)
                                # Exact intended synthetic boundary, to avoid float noise.
                                if s not in ("IX0001", "9001", "9002"):
                                    q["closePrice"] = price
                                return q
                        client = PriceFixture(direction=d)
                        result = audit_once(client, now=NOW, daily=DAILY, coverage_slot=0,
                                            balanced=balanced, clock=lambda: NOW)
                        rows = result["verified_signals"]
                        self.assertEqual(len(rows), 5)
                        self.assertTrue(all(s["owner_price_ok"] is allowed for s in rows))
                        self.assertTrue(all("closePrice" not in s for s in rows))
                        self.assertEqual(len(client.calls), 32)
                        payloads = prepare_private_push_payloads(rows, now=NOW, allow_balanced=balanced)
                        self.assertEqual(len(payloads), 5 if allowed else 0)
                        self.assertTrue(all("owner_price_ok" not in p and "price" not in json.dumps(p)
                                            for p in payloads))
                        self.assertEqual(result["diagnostics"].get("符合策略但超過個人推播股價上限", 0),
                                         0 if allowed else 5)

    def signal(self, symbol, direction="LONG_CONDITIONS", flag=True, profile="A"):
        checks = BALANCED_CHECKS if profile == "B" else REQUIRED_CHECKS
        return dict(symbol=symbol, direction=direction, at=NOW.isoformat(), sample=False,
                    checks={k: True for k in checks}, strategy_profile=profile, owner_price_ok=flag)

    def test_bridge_missing_flag_and_malformed_values_fail_closed(self):
        for profile in ("A", "B"):
            for direction in ("LONG_CONDITIONS", "SHORT_CONDITIONS"):
                for flag in (False, None, 1, "true", []):
                    self.assertEqual(prepare_private_push_payloads(
                        [self.signal("1000", direction, flag, profile)], now=NOW,
                        allow_balanced=True), [])
                absent = self.signal("1000", direction, True, profile)
                del absent["owner_price_ok"]
                self.assertEqual(prepare_private_push_payloads([absent], now=NOW,
                                 allow_balanced=True), [])

    def test_dispatch_blocks_high_or_unknown_before_reservation_both_sides(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            config = root / "optin.json"
            config.write_text(json.dumps(dict(
                mode="private-owner-alerts", enabled=True, personal_fugle_use_confirmed=True,
                broker_permission_verified=True, broker_sell_first_verified=True,
                iphone_connection_test_confirmed=True, vapid_subject="mailto:fixture@example.org",
                device_sha256=hashlib.sha256(b"synthetic").hexdigest())), encoding="utf-8")
            (root / "vapid-private.pem").write_text("synthetic", encoding="utf-8")
            db = root / "push.sqlite3"
            with closing(sqlite3.connect(db)) as connection, connection:
                connection.execute("CREATE TABLE sent(signal_id TEXT PRIMARY KEY, sent_at TEXT)")
            absent = self.signal("1002")
            del absent["owner_price_ok"]
            result = dict(status="completed", verified_signals=[
                self.signal("1000", flag=False), self.signal("1001", "SHORT_CONDITIONS", flag=False),
                absent, self.signal("1003", "LONG_CONDITIONS"), self.signal("1004", "SHORT_CONDITIONS")])
            sent = Mock(return_value=1)
            kwargs = dict(now=NOW, clock_source=lambda: NOW, config_path=config,
                          private_root=root, delivery=sent)
            with patch("v108.local_dispatch.owner_device_matches", return_value=True):
                out = dispatch_from_private_audit(result, **kwargs)
                repeat = dispatch_from_private_audit(result, **kwargs)
                # A previously high-priced stock may become affordable in a later scan;
                # skipping it must not have reserved its signal ID.
                later = dispatch_from_private_audit(dict(status="completed", verified_signals=[
                    self.signal("1000")]), **kwargs)
            self.assertEqual(out["push_skip_owner_price"], 3)
            self.assertEqual(out["notifications_sent"], 2)
            self.assertEqual(repeat["notifications_sent"], 0)
            self.assertEqual(later["notifications_sent"], 1)
            self.assertEqual([call.args[0]["symbol"] for call in sent.call_args_list],
                             ["1003", "1004", "1000"])
            with closing(sqlite3.connect(db)) as connection, connection:
                ids = [r[0] for r in connection.execute("SELECT signal_id FROM local_dispatch_attempts")]
            self.assertEqual(len(ids), 3)
            self.assertFalse(any(":1001:" in i or ":1002:" in i for i in ids))


if __name__ == "__main__":
    unittest.main()

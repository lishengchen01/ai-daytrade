import unittest
from dataclasses import replace
from datetime import timedelta
from v109.integration_lab.server import NOW, make_snapshot
from v109.integration_lab.manual_guide import PositionFixture,guide

class GuideTests(unittest.TestCase):
    def setUp(self):
        x=make_snapshot("all","qualified")
        self.p=x["plan_preview"];self.c=x["candidates"][0]
        self.pos=PositionFixture(self.c["signalId"],"long",NOW)
    def get(self, **kw):
        return guide(self.p,self.c,replace(self.pos,**kw),now=NOW)
    def test_entry_non_executable(self):
        r=self.get();self.assertEqual(r["state"],"entry_example");self.assertEqual(r["entry_side"],"buy");self.assertEqual(r["approved_lots"],0);self.assertFalse(r["order_allowed"])
    def test_long_protection(self):
        r=self.get(filled_shares=1000,open_shares=1000)
        self.assertEqual((r["state"],r["exit_side"],r["stop_relation"],r["profit_relation"],r["fixture_lots"]),("protection_example","sell","le","ge",1))
    def test_short_protection(self):
        r=make_snapshot("short","filled_short")["manual_guide"]
        self.assertEqual((r["state"],r["exit_side"],r["stop_relation"],r["profit_relation"]),("protection_example","buy","ge","le"))
    def test_partial_odd_lot(self):
        self.assertEqual(self.get(filled_shares=500,open_shares=500)["state"],"odd_lot_review")
    def test_pending_entry(self):
        self.assertEqual(self.get(pending_entry_shares=1000)["state"],"pending_entry_review")
    def test_existing_protection(self):
        r=self.get(filled_shares=1000,open_shares=1000,reserved_exit_shares=1000,existing_protection=True)
        self.assertEqual(r["state"],"existing_protection_review");self.assertNotIn("fixture_lots",r)
    def test_overfilled_or_negative(self):
        for kw in (dict(filled_shares=2000,open_shares=2000),dict(filled_shares=-1),dict(open_shares=1000),dict(reserved_exit_shares=1)):
            self.assertEqual(self.get(**kw)["state"],"position_unverified")
    def test_stale_or_future_position(self):
        for t in (NOW-timedelta(seconds=16),NOW+timedelta(seconds=1)):
            self.assertEqual(self.get(checked_at=t)["state"],"position_unverified")
    def test_wrong_binding(self):
        self.assertEqual(self.get(signal_id="wrong")["state"],"position_unverified")
    def test_unverified_or_nonfixture(self):
        for kw in (dict(verified=False),dict(fixture_only=False)):
            self.assertEqual(self.get(**kw)["state"],"position_unverified")
    def test_expired_position_not_discarded(self):
        x=make_snapshot("all","position_expired")
        self.assertEqual(x["candidates"],[]);self.assertIsNone(x["plan_preview"])
        self.assertEqual(x["manual_guide"]["state"],"position_requires_review")
    def test_partial_exit_requires_review(self):
        self.assertEqual(self.get(filled_shares=1000,open_shares=0)["state"],"closed_position")
    def test_authorization_blocked_no_guide(self):
        self.assertIsNone(make_snapshot("all","authorization_blocked")["manual_guide"])
if __name__=="__main__": unittest.main()

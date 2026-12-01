import unittest
from dataclasses import replace
from v109.integration_lab.risk_preview import preview, synthetic_fixture, TRADE_RISK

class RiskPreviewTests(unittest.TestCase):
    def setUp(self): self.f=synthetic_fixture()
    def check_blocked(self,**kw):
        r=preview(replace(self.f,**kw))
        self.assertEqual(r["research_lots"],0)
        self.assertEqual(r["approved_lots"],0)
        self.assertFalse(r["order_allowed"])
        return r["status"]
    def test_fixture_preview(self):
        r=preview(self.f)
        self.assertEqual(r["status"],"research_preview")
        self.assertEqual(r["research_lots"],1)
        self.assertEqual(r["approved_lots"],0)
        self.assertFalse(r["order_allowed"])
        self.assertLessEqual(r["risk_cents"],TRADE_RISK)
        self.assertGreaterEqual(r["net_tp2_cents"],2*r["risk_cents"])
    def test_missing_account(self):
        for k in ("account_verified","account_fresh","eligibility_verified","price_grid_verified"):
            self.check_blocked(**{k:False})
    def test_non_fixture(self): self.check_blocked(fixture_only=False)
    def test_invalid_numeric(self):
        for n in (-1,True,1.5,None): self.check_blocked(available_cash=n)
    def test_bad_geometry(self): self.check_blocked(stop=5100)
    def test_stop_distance(self): self.check_blocked(stop=4600)
    def test_insufficient_cash(self): self.check_blocked(available_cash=100)
    def test_broker_limit(self): self.check_blocked(available_broker_notional=100)
    def test_single_limit(self): self.check_blocked(symbol_notional=20_000_000,exposure=20_000_000,used_notional=20_000_000,occupied_symbols=1)
    def test_total_limit(self): self.check_blocked(exposure=60_000_000,used_notional=60_000_000,occupied_symbols=3)
    def test_nominal_limit(self): self.check_blocked(used_notional=100_000_000)
    def test_three_symbols(self): self.check_blocked(occupied_symbols=3)
    def test_daily_loss(self): self.check_blocked(realized_loss=400_000,reserved_risk=100_000)
    def test_cost_can_block(self): self.check_blocked(min_commission=200_000)
    def test_net_rr(self): self.check_blocked(tp1=5100,tp2=5150)
    def test_short(self):
        r=preview(replace(self.f,direction="short",stop=5100,tp1=4800,tp2=4650))
        self.assertEqual(r["status"],"research_preview")
        self.assertEqual(r["approved_lots"],0)
        self.assertGreaterEqual(r["net_tp2_cents"],2*r["risk_cents"])
    def test_inconsistent_exposure(self): self.check_blocked(symbol_notional=100,exposure=0)
    def test_adverse_fill(self): self.check_blocked(slippage_per_share=100)
if __name__=="__main__": unittest.main()

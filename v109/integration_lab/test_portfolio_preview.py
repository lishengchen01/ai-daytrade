import unittest
from dataclasses import replace
from datetime import datetime,timezone,timedelta
from v109.integration_lab.risk_preview import synthetic_fixture,DAY_RISK
from v109.integration_lab.portfolio_preview import Portfolio,Occupancy,Idea,allocate
NOW=datetime(2026,12,3,2,tzinfo=timezone.utc)
def acct(**kw):
    return replace(Portfolio(NOW,60_000_000,60_000_000,0,0,(),True),**kw)
def idea(s,**kw):
    return Idea("fixture-"+s,NOW,replace(synthetic_fixture(),**kw))
class PortfolioTests(unittest.TestCase):
    def test_shared_cash(self):
        a=acct(cash_before_holds=8_000_000)
        r=allocate(a,(idea("a"),idea("b")),NOW)
        self.assertEqual(r["items"][0]["status"],"research_reserved")
        self.assertEqual(r["items"][1]["research_lots"],0)
        self.assertGreaterEqual(r["remaining_cash_cents"],0)
        self.assertEqual(r["approved_lots"],0)
    def test_daily_risk_shared(self):
        a=acct(realized_loss=350_000)
        r=allocate(a,(idea("a"),idea("b")),NOW)
        self.assertEqual(r["items"][0]["status"],"research_reserved")
        self.assertEqual(r["items"][1]["research_lots"],0)
        self.assertLessEqual(r["reserved_risk_cents"]+a.realized_loss,DAY_RISK)
    def test_pending_occupancy_and_limit(self):
        p=tuple(Occupancy("fixture-"+s,1_000_000,10_000,1_010_000) for s in ("a","b","c"))
        r=allocate(acct(positions=p,used_notional=3_000_000),(idea("d"),idea("a")),NOW)
        self.assertEqual(r["occupied_symbols"],3)
        self.assertTrue(all(x["research_lots"]==0 for x in r["items"]))
    def test_duplicate_and_opposite_direction(self):
        short=idea("a",direction="short",stop=5100,tp1=4800,tp2=4650)
        r=allocate(acct(),(short,idea("a")),NOW)
        self.assertEqual(r["items"][0]["status"],"research_reserved")
        self.assertEqual(r["items"][1]["status"],"duplicate_or_existing_symbol")
    def test_expiry_and_unverified_source(self):
        for stamp in (NOW-timedelta(seconds=91),NOW+timedelta(seconds=1)):
            self.assertEqual(allocate(acct(observed_at=stamp),(idea("a"),),NOW)["approved_lots"],0)
            self.assertEqual(allocate(acct(observed_at=stamp),(idea("a"),),NOW)["status"],"missing_fresh_complete_fixture")
            r=allocate(acct(),(replace(idea("a"),issued_at=stamp),),NOW)
            self.assertEqual(r["items"][0]["status"],"expired_idea")
        for a in (acct(source_complete=False),acct(fixture_only=False)):
            self.assertEqual(allocate(a,(idea("a"),),NOW)["items"],())
    def test_no_implicit_real_or_cost_acceptance(self):
        for i in (idea("a",fixture_only=False),idea("a",price_grid_verified=False),idea("a",eligibility_verified=False),idea("a",commission_ppm=-1)):
            r=allocate(acct(),(i,),NOW)
            self.assertEqual(r["items"][0]["research_lots"],0)
            self.assertFalse(r["order_allowed"])
    def test_inconsistent_pending_rejected(self):
        p=Occupancy("fixture-a",1_000_000,1,0)
        self.assertEqual(allocate(acct(positions=(p,),used_notional=1_000_000),(),NOW)["status"],"invalid_occupancy")
        p=replace(p,cash_hold=1_000_000)
        self.assertEqual(allocate(acct(positions=(p,)),(),NOW)["status"],"account_limits_or_inconsistent")
    def test_pending_cash_hold_and_broker_room(self):
        p=Occupancy("fixture-a",2_000_000,10_000,2_100_000)
        r=allocate(acct(positions=(p,),used_notional=2_000_000,broker_room_before_holds=6_000_000),(idea("b"),),NOW)
        self.assertEqual(r["items"][0]["research_lots"],0)
        self.assertEqual(r["remaining_broker_cents"],4_000_000)
if __name__=="__main__":unittest.main()

import unittest
from dataclasses import replace
from v109.integration_lab.plan_preview import Structure, build_plan, candidate_preview
from v109.integration_lab.risk_preview import synthetic_fixture

class PlanPreviewTests(unittest.TestCase):
    def setUp(self):
        self.f=synthetic_fixture()
        self.s=Structure(5000,4900,10,4000,6000)
    def test_long_geometry_and_costs(self):
        r=build_plan("long",self.s,self.f)
        self.assertEqual(r["status"],"research_preview")
        self.assertEqual((r["entry_low_cents"],r["entry_high_cents"],r["limit_cents"],r["stop_cents"]),(5000,5020,5020,4890))
        self.assertEqual(r["tp1_cents"],5280)
        self.assertEqual(r["tp2_cents"],5410)
        self.assertEqual(r["research_lots"],1)
        self.assertEqual(r["approved_lots"],0)
        self.assertFalse(r["order_allowed"])
        self.assertGreaterEqual(r["net_tp2_cents"],2*r["risk_cents"])
        self.assertLessEqual(r["risk_cents"],200000)
    def test_short_geometry_and_reserve(self):
        r=build_plan("short",replace(self.s,structure_stop=5100),replace(self.f,direction="short"))
        self.assertEqual(r["status"],"research_preview")
        self.assertEqual((r["entry_low_cents"],r["entry_high_cents"],r["limit_cents"],r["stop_cents"]),(4980,5000,4980,5110))
        self.assertEqual((r["tp1_cents"],r["tp2_cents"]),(4720,4590))
        self.assertGreaterEqual(r["exposure_cents"],5000*1000*r["research_lots"])
    def test_missing_account(self):
        r=build_plan("long",self.s,replace(self.f,account_verified=False))
        self.assertEqual(r["status"],"risk_or_account_blocked")
        self.assertNotIn("limit_cents",r)
        self.assertEqual(r["approved_lots"],0)
    def test_bad_grid(self):
        self.assertEqual(build_plan("long",replace(self.s,pivot=5001),self.f)["status"],"invalid_grid_or_limits")
    def test_invalid_numbers(self):
        for n in (True,0,-1,1.1):
            self.assertEqual(build_plan("long",replace(self.s,grid=n),self.f)["status"],"invalid_structure")
    def test_wrong_structure(self):
        self.assertEqual(build_plan("long",replace(self.s,structure_stop=5100),self.f)["status"],"invalid_structure")
    def test_limit_blocked(self):
        self.assertEqual(build_plan("long",replace(self.s,upper_limit=5300),self.f)["status"],"outside_synthetic_limits")
    def test_daily_budget(self):
        self.assertEqual(build_plan("long",self.s,replace(self.f,realized_loss=500000))["research_lots"],0)
    def test_nonfixture(self):
        self.assertEqual(build_plan("long",self.s,replace(self.f,fixture_only=False))["status"],"invalid_fixture")
    def test_binding(self):
        c=dict(direction="LONG_CONDITIONS",signalId="synthetic-id",expiresAt="synthetic-expiry")
        r=candidate_preview(c)
        self.assertEqual(r["signal_id"],c["signalId"])
        self.assertEqual(r["expires_at"],c["expiresAt"])
    def test_work_bound(self):
        s=Structure(100000,99900,1,90000,110000)
        self.assertEqual(build_plan("long",s,self.f)["status"],"grid_work_bound")
if __name__=="__main__": unittest.main()

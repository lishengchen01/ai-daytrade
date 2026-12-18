import unittest
from datetime import date
from v1071.scanner import _candidate_rows
from v1071.audit_live import audit_once
from v109.test_scanner_coverage_candidate import FakeClient, AffordableMixin, NOW, DAILY, DAY
from v108.signal_bridge import prepare_private_push_payloads
from v109.independent_live_observation import family_counts
from v109.session_close_review import review

class UpgradeTests(unittest.TestCase):
    def test_prior_close_orders_only_not_a_gate(self):
        rows=[dict(x, close=200 if i<5 else 80) for i,x in enumerate(DAILY["rows"])]
        data={"rows":rows}
        picks,prev=_candidate_rows(data,DAY,coverage_slot=0,balanced=True,owner_price_priority=True)
        self.assertEqual([r["symbol"] for r in picks[:5]],["1005","1006","1007","1008","1009"])
        self.assertEqual(len(prev),len(rows))
        original,_=_candidate_rows(data,DAY,coverage_slot=0,balanced=True)
        self.assertEqual([r["symbol"] for r in original[:5]],["1000","1001","1002","1003","1004"])

    def test_high_qualified_does_not_hide_affordable_extra(self):
        class Mixed(FakeClient):
            def quote(self,s):
                q=super().quote(s)
                if s=="1005":
                    for k in ("previousClose","closePrice","avgPrice"):q[k]*=.8
                return q
            def minute_candles(self,s):
                p=super().minute_candles(s)
                if s=="1005":
                    for b in p["data"]:
                        for k in ("open","high","low","close"):b[k]*=.8
                return p
        c=Mixed()
        result=audit_once(c,now=NOW,daily=DAILY,clock=lambda:NOW,coverage_slot=0,owner_price_priority=True)
        rows=result["verified_signals"]
        self.assertEqual(len(rows),6)
        self.assertEqual([p["symbol"] for p in prepare_private_push_payloads(rows,now=NOW)],["1005"])
        self.assertLessEqual(len(c.calls),45)

    def test_duplicate_families_count_per_direction(self):
        paths=("opening_range_breakout","rolling_structure_breakout","relative_volume_breakout",
               "bar_vwap_pullback","trend_pullback_resume")
        self.assertEqual(family_counts([("LONG",paths)]),(5,2,3,0))
        self.assertEqual(family_counts([("LONG",paths),("SHORT",("range_mean_reversion",))]),(6,3,3,1))
    def test_session_review_distinguishes_unknown_and_duplicate_slots(self):
        day=date(2026,12,18)
        row={"coverage_mode":"m1_trial","checked_at":"2026-12-18T09:07:20+08:00",
             "scan_slot":"2026-12-18T09:07:00+08:00","status":"completed","qualified_count":2,
             "attempted_alerts":1,"notifications_sent":1}
        other={**row,"scan_slot":"2026-12-18T09:08:00+08:00","status":"blocked_or_error"}
        r=review([row,row,other],day)
        self.assertEqual((r["expected_m1_minutes"],r["observed_slots"],r["completed_minutes"]),(254,2,1))
        self.assertIsNone(r["aggregate"]["push_skip_owner_price"])
        self.assertEqual(r["aggregate"]["notifications_sent"],{"sum":1,"reported":1})
        self.assertEqual(r["status_counts"]["blocked_or_error"],1)
if __name__=="__main__":unittest.main()

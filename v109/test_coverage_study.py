import unittest
from datetime import date, datetime, timezone, timedelta
from v109 import coverage_study as c
from v1071.scanner import _candidate_rows

DAY=date(2026,12,1)

def fixture(n=20):
    return [dict(symbol=str(1000+i),date="2026-11-30",
                 change=3 if i%2 else -3,volume=10000-i) for i in range(n)]

class CoverageTests(unittest.TestCase):
    def test_original_baseline(self):
        rows=fixture()
        a,_=_candidate_rows({"rows":rows},DAY.isoformat())
        self.assertEqual(c.pool(rows,DAY)[:5],a)
    def test_original_filter_preserved(self):
        rows=fixture(5)
        rows[0]["change"]=1.99
        rows[1]["change"]=4.01
        rows[2]["volume"]=499
        rows[3]["change"]=True
        self.assertEqual(c.pool(rows,DAY),rows[4:])
    def test_stale_and_duplicate_fail_closed(self):
        rows=fixture()
        self.assertEqual(c.pool(rows,date(2026,12,2)),[])
        self.assertEqual(c.pool(rows+[rows[0]],DAY),[])
        self.assertEqual(c.pool(rows,date(2026,12,5)),[])
    def test_six_round_coverage(self):
        d=c.compare(c.pool(fixture(),DAY),6)
        self.assertEqual((d["fixed_unique"],d["rotating_unique"]),(5,20))
        self.assertEqual(d["requests_per_round_bound"],32)
    def test_rotation_anchor_and_no_duplicates(self):
        ranked=c.pool(fixture(),DAY)
        for slot in range(51):
            batch=c.rotation(ranked,slot)
            self.assertEqual(batch[:2],ranked[:2])
            self.assertEqual(len({r["symbol"] for r in batch}),5)
    def test_small_pool_unchanged(self):
        for n in range(6):
            ranked=c.pool(fixture(n),DAY)
            self.assertEqual(c.rotation(ranked,25),ranked)
    def test_budget(self):
        self.assertEqual(c.request_bound(5),32)
        self.assertEqual(c.request_bound(7),44)
        with self.assertRaises(ValueError):
            c.rotation(fixture(),0,n=8)
    def test_slot(self):
        tw=timezone(timedelta(hours=8))
        self.assertEqual(c.slot_at(datetime(2026,12,1,9,7,tzinfo=tw)),0)
        self.assertEqual(c.slot_at(datetime(2026,12,1,13,20,tzinfo=tw)),50)
        self.assertIsNone(c.slot_at(datetime(2026,12,1,13,21,tzinfo=tw)))
        self.assertIsNone(c.slot_at(datetime(2026,12,1,9,7)))
    def test_overlap_distinguishes_joint_from_marginal(self):
        d=c.overlap([{"a":False,"b":False},{"a":True,"b":True},
                     {"a":False,"b":True},{"a":True},{"a":1,"b":True}],["a","b"])
        self.assertEqual((d["valid"],d["invalid"],d["all_pass"]),(3,2,1))
        self.assertEqual(d["failure_counts"],{"a":2,"b":1})
        self.assertEqual(d["joint_failures"],{("a","b"):1})

    def test_same_population_gate_bounds(self):
        failures={"first5m_direction":18,"close_end_wick20pct":18,
                  "first5m_volume10pct":18,"vwap":18,"breakout_retest":18,
                  "market_and_sector":7,"gap2to4":4}
        for k in failures:
            self.assertEqual(c.gate_removal_bounds(18,failures,[k])["upper"],0)
        omit=["first5m_direction","close_end_wick20pct","first5m_volume10pct","vwap"]
        self.assertEqual(c.gate_removal_bounds(18,failures,omit)["upper"],0)
        out=c.gate_removal_bounds(18,failures,omit+["breakout_retest"])
        self.assertEqual((out["lower"],out["upper"]),(0,11))
        self.assertEqual(len(out["unknown_checks"]),2)
    def test_bounds_complete_counts_without_joint_assumptions(self):
        counts=dict.fromkeys(c.REQUIRED_GATES,0)
        counts.update(vwap=2,breakout_retest=3)
        out=c.gate_removal_bounds(10,counts)
        self.assertEqual((out["lower"],out["upper"]),(5,7))
        self.assertEqual(c.gate_removal_bounds(10,counts,["vwap"])["lower"],7)
    def test_bounds_fail_closed(self):
        for bad in ({"vwap":11},{"vwap":True},{"unknown":0},{"vwap":-1}):
            with self.assertRaises(ValueError):c.gate_removal_bounds(10,bad)
        with self.assertRaises(ValueError):
            c.gate_removal_bounds(10,{},["daytrade_qualification"])
        with self.assertRaises(ValueError):
            c.gate_removal_bounds(10,{},["private_license_acknowledged"])
        self.assertEqual(c.gate_removal_bounds(10,{})["lower"],0)

if __name__=="__main__":
    unittest.main()

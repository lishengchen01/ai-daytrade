import unittest
from datetime import datetime,timedelta
from zoneinfo import ZoneInfo
from v109.coverage_strategy_study import FixturePool,plan,compare,patterns

TW=ZoneInfo("Asia/Taipei")
START=datetime(2026,12,4,9,0,tzinfo=TW)

def fixture(side="LONG", volume=30):
    rows=[]
    for i in range(6):
        rows.append(dict(date=(START+timedelta(minutes=i)).isoformat(),
                         open=100,high=101,low=99,close=100,volume=10))
    rows.append(dict(date=(START+timedelta(minutes=6)).isoformat(),
                     open=100,high=104 if side=="LONG" else 101,
                     low=99 if side=="LONG" else 96,
                     close=103 if side=="LONG" else 97,volume=volume))
    return dict(sample=True,data=rows)

class CoverageStudy(unittest.TestCase):
    def test_equal_width_and_faster_coverage(self):
        p=FixturePool(tuple("fixture-"+str(i) for i in range(25)))
        r=compare(p,10)
        self.assertEqual(r["five_minute_rotation"],dict(unique_planned=9,planned_visits=70,max_width=7,unvisited=16))
        self.assertEqual(r["one_minute_rotation"],dict(unique_planned=25,planned_visits=70,max_width=7,unvisited=0))
        self.assertEqual(plan(p,0),plan(p,0,faster=True))
        self.assertEqual(plan(p,1)[:5],plan(p,1,faster=True)[:5])
    def test_blocked_minutes_and_no_duplicates(self):
        p=FixturePool(tuple("fixture-"+str(i) for i in range(8)))
        self.assertEqual(len(set(plan(p,2,faster=True))),7)
        r=compare(p,3,blocked=(0,1,2))
        self.assertTrue(all(x["planned_visits"]==0 and x["unvisited"]==8 for x in r.values()))
    def test_small_pool_and_invalid_inputs(self):
        self.assertEqual(plan(FixturePool(("fixture-1",)),1),("fixture-1",))
        for p in (FixturePool(("2330",)),FixturePool(("fixture-1","fixture-1")),FixturePool(("fixture-1",),False)):
            with self.assertRaises(ValueError):plan(p,0)
        with self.assertRaises(ValueError):compare(FixturePool(()),3,blocked=(3,))
    def test_independent_long_and_short_are_wait_only(self):
        for side in ("LONG","SHORT"):
            r=patterns(fixture(side),START+timedelta(minutes=7))
            self.assertIn("relative_volume_breakout",dict(r["hypotheses"])[side])
            self.assertIn("rolling_structure_breakout",dict(r["hypotheses"])[side])
            self.assertEqual(r["direction"],"WAIT")
            self.assertTrue(r["sample"])
            self.assertFalse(r["push_allowed"] or r["trade_action_enabled"] or r["place_order"])
    def test_low_volume_and_unclosed_bar(self):
        r=patterns(fixture(volume=10),START+timedelta(minutes=7))
        self.assertNotIn("relative_volume_breakout",dict(r["hypotheses"])["LONG"])
        r=patterns(fixture(),START+timedelta(minutes=6))
        self.assertEqual(r["hypotheses"],())
    def test_real_and_incomplete_data_rejected(self):
        p=fixture();p["sample"]=False
        with self.assertRaises(ValueError):patterns(p,START+timedelta(minutes=7))
        p=fixture();del p["data"][2]
        with self.assertRaises(ValueError):patterns(p,START+timedelta(minutes=7))
    def test_vwap_pullback_both_sides(self):
        for side in ("LONG","SHORT"):
            p=fixture(side)
            p["data"][6].update(open=100,close=102 if side=="LONG" else 98,high=103,low=97)
            p["data"].append(dict(date=(START+timedelta(minutes=7)).isoformat(),
                open=100,high=103,low=97,close=102 if side=="LONG" else 98,volume=10))
            r=patterns(p,START+timedelta(minutes=8))
            self.assertIn("bar_vwap_pullback",dict(r["hypotheses"])[side])
if __name__=="__main__":unittest.main()

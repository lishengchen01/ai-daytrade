import unittest
from datetime import timedelta,datetime
from unittest.mock import Mock
from v1071.strategy import TW
from v108.m1_runtime import M1Runtime,Round
from v109.live_local_patterns import research,inspect_bars
from v109.independent_live_observation import pool,observe,previous_session

NOW=datetime(2026,12,8,10,0,tzinfo=TW)
def bars(s="1000",missing=(),side=1):
    rows=[]
    for i in range(60):
        if i in missing:continue
        rows.append(dict(date=(NOW.replace(hour=9)+timedelta(minutes=i)).isoformat(),open=100,high=101,low=99,close=100,volume=100))
    if rows and 59 not in missing:
        rows[-1].update(high=104 if side==1 else 101,low=99 if side==1 else 96,close=104 if side==1 else 96,volume=300)
    return dict(date=NOW.date().isoformat(),symbol=s,timeframe="1",data=rows)

class Local(unittest.TestCase):
    def test_middle_gap_does_not_block_recent_patterns(self):
        for side in (1,-1):
            r=research(bars(missing=(20,),side=side),"1000",NOW)
            self.assertTrue(r["missing_internal"])
            self.assertNotIn("bar_vwap_pullback",r["available"])
            self.assertIn("opening_range_breakout",r["available"])
            self.assertIn("rolling_structure_breakout",dict(r["hypotheses"])["LONG" if side==1 else "SHORT"])
            self.assertIn("relative_volume_breakout",dict(r["hypotheses"])["LONG" if side==1 else "SHORT"])
            self.assertFalse(r["push_allowed"] or r["place_order"])
    def test_opening_gap_and_latest_gap_are_distinct(self):
        r=research(bars(missing=(0,)),"1000",NOW)
        self.assertTrue(r["missing_opening"])
        self.assertNotIn("opening_range_breakout",r["available"])
        self.assertIn("rolling_structure_breakout",r["available"])
        r=research(bars(missing=(59,)),"1000",NOW)
        self.assertTrue(r["missing_latest"])
        self.assertEqual(r["hypotheses"],())
        self.assertEqual(r["available"],())
    def test_invalid_and_future_bar(self):
        p=bars();p["data"].append(p["data"][0])
        with self.assertRaises(ValueError):research(p,"1000",NOW)
        p=bars();p["sample"]=True
        with self.assertRaises(ValueError):research(p,"1000",NOW)
        p=bars();p["data"].append(dict(date=NOW.isoformat(),open=1,high=999,low=1,close=999,volume=999))
        self.assertEqual(research(p,"1000",NOW),research(bars(),"1000",NOW))
    def test_liquidity_pool_no_change_filter(self):
        d={"rows":[dict(date="2026-12-07",symbol=s,volume=v,change=c) for s,v,c in [("1000",50,0),("1001",60,-9),("1002",40,9),("1003",100,3)]]}
        self.assertEqual(pool(d,NOW,{"1003"}),("1001","1000","1002"))
        self.assertEqual(pool(d,NOW+timedelta(days=1)),())
        self.assertEqual(previous_session(datetime(2027,2,11).date()).isoformat(),"2027-02-01")
    def test_spare_observation_and_legacy_gap_block(self):
        c=Mock(spec=["minute_candles"]);c.minute_candles.side_effect=lambda s:bars(s,missing=(20,))
        g=("2026-12-08","B","private-alerts")
        o=M1Runtime(client=c,wall=lambda:NOW,monotonic=lambda:100.,grant=lambda _:g,settings=lambda:None,audit=lambda *a:None,dispatch=lambda *a:None,aggregate=lambda x:x)
        o.not_before=100.
        r=Round(o,NOW,100.);r.independent_pool=("1000","1001")
        self.assertFalse(observe(r,g,lambda _:False)["independent_enabled"])
        c.minute_candles.assert_not_called()
        self.assertEqual(r.minute_candles("1000")["data"],[])
        self.assertEqual(r.bar_diagnostics["bars_missing_internal"],1)
        self.assertEqual(observe(r,g,lambda _:True)["independent_candidates"],1)
        self.assertEqual(observe(r,g,lambda _:True)["independent_candidates"],1)
        self.assertEqual(c.minute_candles.call_args_list[-1].args,("1001",))
        o.times.extend([100.]*37)
        self.assertEqual(observe(r,g,lambda _:True)["independent_skipped"],1)
        self.assertEqual(c.minute_candles.call_count,3)

if __name__=="__main__":unittest.main()

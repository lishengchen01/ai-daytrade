import unittest
from datetime import datetime,timedelta
from zoneinfo import ZoneInfo
from unittest.mock import patch
from v109.smc_ob_study import study,NAME
from v109.coverage_strategy_study import patterns

START=datetime(2026,12,4,9,0,tzinfo=ZoneInfo("Asia/Taipei"))

def reflect(o,h,l,c):
    return (200-o,200-l,200-h,200-c)

def fixture(side="LONG",ret=(105,106,102,104)):
    def ohlc(t,values):
        if side=="SHORT":values=reflect(*values)
        o,h,l,c=values
        return dict(date=t,open=o,high=h,low=l,close=c,volume=10)
    daily=dict(sample=True,data=[
        ohlc("2026-12-02",(100,110,90,100)),
        ohlc("2026-12-03",(100,105,88,100))])
    rows=[]
    seq=[(100,102,99,101),(101,103,100,102),
         (102,103,100,101),(101,106,101,105),ret,
         (104,105,102,104),(104,105,102,104)]
    for i in range(155):
        values=(100,110,90,100) if i<60 else (100,105,88,100) if i<120 else seq[(i-120)//5]
        rows.append(ohlc((START+timedelta(minutes=i)).isoformat(),values))
    return dict(sample=True,data=rows),daily

def at(n):return START+timedelta(minutes=n)

class SMCStudy(unittest.TestCase):
    def test_long_and_short_confirmed_only_after_retest(self):
        for side in ("LONG","SHORT"):
            p,d=fixture(side)
            for n in (60,119,120,139,140,144):
                self.assertIsNone(study(p,d,at(n))["smc_event"])
            out=study(p,d,at(145))
            self.assertEqual(out["smc_event"]["side"],side)
            self.assertIn(NAME,dict(out["hypotheses"])[side])
            self.assertEqual(out["smc_event"]["h1_sweep_at"],at(120).isoformat())
            self.assertEqual(out["smc_event"]["ob_at"],at(130).isoformat())
            self.assertEqual(out["smc_event"]["displacement_at"],at(140).isoformat())
            self.assertEqual(out["smc_event"]["retest_at"],at(145).isoformat())
            self.assertTrue(out["sample"])
            self.assertEqual(out["direction"],"WAIT")
            self.assertFalse(out["push_allowed"] or out["place_order"] or out["trade_action_enabled"])
    def test_no_repeat_on_intermediate_m1_or_next_m5(self):
        p,d=fixture()
        self.assertIsNotNone(study(p,d,at(145))["smc_event"])
        for n in (146,149,150,155):
            self.assertIsNone(study(p,d,at(n))["smc_event"])
    def test_failed_or_invalidated_first_touch_consumes_setup(self):
        for ret in ((105,106,102,102),(105,106,99,104)):
            p,d=fixture(ret=ret)
            self.assertIsNone(study(p,d,at(145))["smc_event"])
            self.assertIsNone(study(p,d,at(150))["smc_event"])
    def test_daily_and_hourly_ambiguity(self):
        p,d=fixture()
        d["data"][1]["high"]=112
        self.assertIsNone(study(p,d,at(145))["smc_event"])
        p,d=fixture()
        p["data"][60]["high"]=112
        self.assertIsNone(study(p,d,at(145))["smc_event"])
    def test_daily_unconfirmed_or_bad_source_fails_closed(self):
        for key,value in (("date","2026-12-04"),("low",0),("high",float("nan"))):
            p,d=fixture();d["data"][1][key]=value
            with self.assertRaises(ValueError):study(p,d,at(145))
        p,d=fixture();d["sample"]=False
        with self.assertRaises(ValueError):study(p,d,at(145))
        p,d=fixture();p["sample"]=False
        with self.assertRaises(ValueError):study(p,d,at(145))
        p,d=fixture();del p["data"][12]
        with self.assertRaises(ValueError):study(p,d,at(145))
    def test_original_paths_unchanged_and_shared_same_side_group(self):
        p,d=fixture()
        out=study(p,d,at(145))
        old=patterns(p,at(145))
        self.assertEqual(tuple((s,tuple(x for x in names if x!=NAME)) for s,names in out["hypotheses"] if any(x!=NAME for x in names)),old["hypotheses"])
        with patch("v109.smc_ob_study.patterns_snapshot",return_value={**old,"hypotheses":(("LONG",("rolling_structure_breakout",)),)}) as eval_old:
            out=study(p,d,at(145))
            self.assertEqual(out["hypotheses"],(("LONG",("rolling_structure_breakout",NAME)),))
            eval_old.assert_called_once()
if __name__=="__main__":unittest.main()

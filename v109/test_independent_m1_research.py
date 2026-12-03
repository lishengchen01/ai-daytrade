import unittest
from datetime import datetime,timedelta
from v1071.strategy import TW
from v109.independent_m1_research import build_snapshot,evaluate
from v108.signal_bridge import prepare_private_push_payloads

START=datetime(2026,12,3,9,0,tzinfo=TW)
def fixture(prices):
    return {"sample":True,"data":[dict(date=(START+timedelta(minutes=i)).isoformat(),
             open=p,high=p+.2,low=p-.2,close=p,volume=10) for i,p in enumerate(prices)]}
def snap(prices):
    return build_snapshot(fixture(prices),START+timedelta(minutes=len(prices)))

class IndependentResearch(unittest.TestCase):
    def test_multiframe_closed_only(self):
        x=fixture(list(range(100,132)))
        s=build_snapshot(x,START+timedelta(minutes=31,seconds=30))
        self.assertEqual([len(s.get(w)) for w in (1,5,15,30,60,240)],[31,6,2,1,0,0])
        b=s.get(30)[0];self.assertEqual((b.open,b.close,b.volume),(100,129,300))
        self.assertEqual(s.get(1)[-1].close,130)
    def test_long_short_overlap_once_and_bridge_rejects(self):
        for side,prices in (("LONG",[100]*5+[101]),("SHORT",[100]*5+[99])):
            s=snap(prices);r=evaluate(s)
            self.assertEqual(r["hypotheses"],((side,("opening_range_breakout","rolling_structure_breakout")),))
            self.assertEqual(r["direction"],"WAIT")
            self.assertFalse(r["push_allowed"])
            self.assertEqual(prepare_private_push_payloads([r],now=s.closed_at,allow_balanced=True,allow_observation=True),[])
    def test_rolling_can_fire_without_opening_range(self):
        r=evaluate(snap([110,90,100,100,100]+[100]*5+[101]))
        self.assertEqual(r["hypotheses"],(("LONG",("rolling_structure_breakout",)),))
    def test_no_repeat_opening_cross(self):
        r=evaluate(snap([100]*5+[101,101]))
        self.assertEqual(r["hypotheses"],())
    def test_missing_duplicate_bad_bar_real_rejected(self):
        now=START+timedelta(minutes=6)
        for mode in ("missing","duplicate","invalid","real"):
            x=fixture([100]*6)
            if mode=="missing":x["data"].pop(2)
            elif mode=="duplicate":x["data"].append(x["data"][2])
            elif mode=="invalid":x["data"][1]["high"]=99
            else:x["sample"]=False
            with self.subTest(mode=mode),self.assertRaises(ValueError):build_snapshot(x,now)
    def test_full_h4_without_partial_h1_or_h4(self):
        s=snap([100]*270)
        self.assertEqual(len(s.get(240)),1)
        self.assertEqual(len(s.get(60)),4)
        self.assertEqual(len(s.get(30)),9)
    def test_current_unclosed_bar_no_lookahead(self):
        s=build_snapshot(fixture([100]*6+[999]),START+timedelta(minutes=6,seconds=20))
        self.assertEqual(evaluate(s)["hypotheses"],())
if __name__=="__main__":unittest.main()

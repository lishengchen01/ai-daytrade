import json, unittest
from datetime import date, time, timedelta
from v109.m1_session_audit import summarize
from v109.research_diagnostics import regime,overlap,chronological_split
from v109.shared_replay import PATHS,Assumptions,replay,_simulate
from v109.independent_m1_research import Bar
from v109.test_smc_ob_study import fixture,at

def row(minute,status,**kw):
    return json.dumps(dict(coverage_mode="m1_trial",checked_at=f"2026-12-04T09:{minute:02}:59+08:00",status=status,**kw))

class SessionAudit(unittest.TestCase):
    def test_unique_slots_and_missing(self):
        lines=[row(7,"completed"),row(8,"m1_early_observation"),
               row(9,"blocked_or_overrun"),row(10,"completed"),row(10,"completed"),
               row(11,"busy"),"invalid json"]
        out=summarize(lines,date(2026,12,4),start=time(9,7),end=time(9,12))
        self.assertEqual(out["expected_slots"],6)
        self.assertEqual(out["completed_status_slots"],2)
        self.assertEqual(out["blocked_status_slots"],1)
        self.assertEqual(out["ambiguous_slots"],1)
        self.assertEqual(out["missing_slots"],2)
        self.assertEqual(out["unparseable_lines"],1)
        self.assertAlmostEqual(out["completed_status_rate"],2/6)
        self.assertFalse(out["release_approved"])
    def test_explicit_slot_over_legacy_timestamp(self):
        out=summarize([row(8,"completed",scan_slot="2026-12-04T09:07:00+08:00")],
                      date(2026,12,4),start=time(9,7),end=time(9,7))
        self.assertEqual(out["legacy_timestamp_rows"],0)
        self.assertTrue(out["status_proxy_meets_90pct"])
        self.assertFalse(out["full_candidate_coverage_verified"])
    def test_full_session_missing_never_passes(self):
        out=summarize([],date(2026,12,4))
        self.assertEqual(out["expected_slots"],254)
        self.assertEqual(out["missing_slots"],254)
        self.assertFalse(out["status_proxy_meets_90pct"])

class Diagnostics(unittest.TestCase):
    def test_directional_overlap_and_exclusive(self):
        a,b,c=PATHS[:3]
        r=overlap({1:(("LONG",(a,b)),),2:(("LONG",(a,)),("SHORT",(c,)))})
        self.assertEqual(r["paths"][a],{"events":2,"exclusive":1})
        self.assertEqual(r["paths"][b],{"events":1,"exclusive":0})
        self.assertEqual(r["pairs"][a+"|"+b]["jaccard"],.5)
        self.assertEqual(r["pairs"][a+"|"+b]["b_in_a"],1)
        self.assertEqual(r["conflicting_bars"],1)
        self.assertIsNone(overlap({})["pairs"][a+"|"+b]["jaccard"])
        with self.assertRaises(ValueError):overlap({1:(("LONG",(a,a)),)})
    def test_regime_unknown_and_causal(self):
        p,_=fixture()
        r=regime(p,at(7),trend_min=.5,volatility_min=.01,window=20)
        self.assertEqual(r["trend"],"unknown")
        r=regime(p,at(120),trend_min=.5,volatility_min=.01,window=20)
        # Changing a future bar cannot change the completed-prefix state.
        p["data"][130]["close"]=p["data"][130]["open"]
        self.assertEqual(r,regime(p,at(120),trend_min=.5,volatility_min=.01,window=20))
        self.assertIn(r["trend"],("up","down","range"))
        p["sample"]=False
        with self.assertRaises(ValueError):regime(p,at(120),trend_min=.5,volatility_min=.01)
    def test_chronological_holdout(self):
        ds=[date(2026,12,i) for i in (1,2,3,4)]
        self.assertEqual(chronological_split(ds,train_count=2)["holdout"],tuple(ds[2:]))
        with self.assertRaises(ValueError):chronological_split(ds[::-1],train_count=2)
    def test_after_cost_profit_factor_and_ablation(self):
        a=Assumptions(.01,2,10,0,0,1000)
        bars=[Bar(at(i),*ohlc,10) for i,ohlc in enumerate(
              [(100,101,99,100),(100,103,100,102),(100,101,98,99)])]
        events={1:(("LONG",(PATHS[0],)),),2:(("LONG",(PATHS[0],)),)}
        r=_simulate(bars,events,a,"combined")
        self.assertEqual(r["profit_factor"],2)
        self.assertEqual(r["profit_factor_status"],"defined")
        p,d=fixture()
        r=replay(p,d,at(146),a)
        self.assertEqual(set(r["leave_one_path_out"]),set(PATHS))
        self.assertIn("signal_overlap",r)
        self.assertFalse(r["push_allowed"] or r["place_order"])
if __name__=="__main__":unittest.main()

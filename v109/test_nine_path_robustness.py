import unittest
from datetime import date,timedelta
from v109.final_patterns import FinalRules,FINAL_PATHS,final_patterns,sector_snapshots
from v109.independent_m1_research import build_snapshot
from v109.extended_patterns import ExtraRules,EXTRA_PATHS
from v109.shared_replay import replay,Assumptions,PATHS
from v109.robustness_study import cost_sensitivity,walk_forward_windows,frozen_forward_report
from v109.test_extended_research import candles
from v109.test_smc_ob_study import fixture,at

RULE=FinalRules(4,.25,.3,2)

def sectors(n):
    return {"fixture-a":candles([100]*n),"fixture-b":candles([100]*n),"fixture-c":candles([100]*n)}

def context(n):
    return dict(benchmark=candles([100]*n),extra_rules=ExtraRules(2,.015,4,.01),
                sector_payloads=sectors(n),target_sector="fixture-a",final_rules=RULE)

class FinalPatterns(unittest.TestCase):
    def test_inside_range_reversal_both_sides(self):
        for side in ("LONG","SHORT"):
            values=[94,106,106,94,97]
            p=candles(values if side=="LONG" else [200-x for x in values])
            p["data"][-1].update(open=94 if side=="LONG" else 106,
                low=93 if side=="LONG" else 102,high=98 if side=="LONG" else 107)
            snap=build_snapshot(p,at(5));ss=sector_snapshots(sectors(5),at(5))
            self.assertEqual(final_patterns(snap,ss,"fixture-a",RULE),((side,FINAL_PATHS[0]),))
            # A sweep beyond the previous range is not this hypothesis.
            p["data"][-1]["low" if side=="LONG" else "high"]=90 if side=="LONG" else 110
            self.assertNotIn((side,FINAL_PATHS[0]),final_patterns(build_snapshot(p,at(5)),ss,"fixture-a",RULE))
    def test_sector_rank_transition_both_sides_and_no_repeat(self):
        for side,d in (("LONG",1),("SHORT",-1)):
            s=sectors(5)
            s["fixture-a"]=candles([100,100,100,100+5*d,100+6*d])
            s["fixture-b"]=candles([100,100,100+d,100+d,100+d])
            p=candles([100,100,100,100+2*d,100+3*d])
            out=final_patterns(build_snapshot(p,at(4)),sector_snapshots(s,at(4)),"fixture-a",RULE)
            self.assertIn((side,FINAL_PATHS[1]),out)
            self.assertNotIn((side,FINAL_PATHS[1]),final_patterns(build_snapshot(p,at(5)),sector_snapshots(s,at(5)),"fixture-a",RULE))
            s["fixture-c"]=s["fixture-a"]
            self.assertNotIn((side,FINAL_PATHS[1]),final_patterns(build_snapshot(p,at(4)),sector_snapshots(s,at(4)),"fixture-a",RULE))
    def test_nine_paths_and_prior_regression(self):
        p,d=fixture();a=Assumptions(.01,2,10,0,0,1000);ctx=context(146)
        out=replay(p,d,at(146),a,**ctx)
        self.assertEqual(set(out["per_path"]),set(PATHS+EXTRA_PATHS+FINAL_PATHS))
        self.assertEqual(len(out["signal_overlap"]["pairs"]),36)
        self.assertEqual(len(out["leave_one_path_out"]),9)
        old=replay(p,d,at(146),a,benchmark=ctx["benchmark"],extra_rules=ctx["extra_rules"])
        self.assertEqual(old["per_path"],{k:out["per_path"][k] for k in old["per_path"]})
        self.assertFalse(out["push_allowed"] or out["place_order"])
        with self.assertRaises(ValueError):replay(p,d,at(146),a,final_rules=RULE)

class Robustness(unittest.TestCase):
    def test_cost_sensitivity_preserves_trades(self):
        p,d=fixture();a=Assumptions(.01,2,10,5,5,1000)
        r=cost_sensitivity(p,d,at(146),a,scenarios=[(0,0),(10,10),(20,20)])
        rows=[s["combined"] for s in r["scenarios"]]
        self.assertGreater(rows[0]["trades"],0)
        self.assertEqual(len({x["trades"] for x in rows}),1)
        self.assertGreater(rows[0]["net"],rows[1]["net"])
        self.assertGreater(rows[1]["net"],rows[2]["net"])
        self.assertFalse(r["push_allowed"] or r["place_order"])
        with self.assertRaises(ValueError):cost_sensitivity(p,d,at(146),a,scenarios=[(-1,0)])
    def test_forward_windows_and_unused_tail(self):
        ds=[date(2026,12,d) for d in (1,2,3,4,7,8,9)]
        r=walk_forward_windows(ds,train_size=2,test_size=2)
        self.assertEqual(r["folds"][0]["test"],tuple(ds[2:4]))
        self.assertEqual(r["folds"][1]["train"],tuple(ds[2:4]))
        self.assertEqual(r["unused_tail"],tuple(ds[6:]))
        self.assertFalse(r["optimization_performed"])
        with self.assertRaises(ValueError):walk_forward_windows(ds[::-1],train_size=2,test_size=2)
    def test_forward_actual_fixture_report(self):
        p,d=fixture()
        earlier=candles([100]*5)
        for row in earlier["data"]:
            row["date"]=(at(0)-timedelta(days=1)+timedelta(minutes=earlier["data"].index(row))).isoformat()
        earlier_daily={"sample":True,"data":[{**d["data"][0],"date":"2026-12-01"},{**d["data"][1],"date":"2026-12-02"}]}
        sessions=[dict(payload=earlier,daily=earlier_daily,end=at(5)-timedelta(days=1)),
                  dict(payload=p,daily=d,end=at(146))]
        a=Assumptions(.01,2,10,0,0,1000)
        r=frozen_forward_report(sessions,a,train_size=1,test_size=1)
        self.assertEqual(r["folds"][0]["held_out"][0]["date"],"2026-12-04")
        self.assertEqual(r["folds"][0]["held_out"][0]["report"],replay(p,d,at(146),a))
        sessions[1]["context"]=context(146)
        with self.assertRaises(ValueError):frozen_forward_report(sessions,a,train_size=1,test_size=1)
if __name__=="__main__":unittest.main()

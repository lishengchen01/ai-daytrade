import unittest
from datetime import date,timedelta
from v109.independent_pool import independent_pool,minute_plan
from v109.shared_replay import Assumptions,replay,_simulate,PATHS
from v109.independent_m1_research import Bar
from v109.test_smc_ob_study import fixture,at

class IndependentPoolTests(unittest.TestCase):
    def payload(self):
        return {"sample":True,"as_of":"2026-12-03","rows":[
            dict(symbol="fixture-"+str(i),date="2026-12-03",turnover=1000-i,
                 normal_equity=True,buy_daytrade=True,sell_daytrade=i%2==0,
                 change=0,gap=0) for i in range(25)]}
    def test_independent_pool_and_budget(self):
        p=self.payload()
        ranked=independent_pool(p,date(2026,12,4),min_turnover=900)
        self.assertEqual(len(ranked),25)
        seen=set()
        for i in range(5):
            r=minute_plan(ranked,i)
            self.assertLessEqual(r["modeled_request_bound"],45)
            self.assertEqual(len(r["candidates"]),7)
            self.assertFalse(r["push_allowed"] or r["place_order"])
            seen.update(x["symbol"] for x in r["candidates"])
        self.assertEqual(len(seen),25)
        self.assertFalse(ranked[1]["short_eligible"])
    def test_no_change_or_gap_fields_needed(self):
        p=self.payload()
        for row in p["rows"]:
            del row["change"];del row["gap"]
        self.assertEqual(len(independent_pool(p,date(2026,12,4),min_turnover=900)),25)
        p["rows"][0]["buy_daytrade"]=False
        self.assertEqual(len(independent_pool(p,date(2026,12,4),min_turnover=900)),24)
    def test_invalid_input(self):
        for k,v in (("sample",False),("as_of","2026-12-02")):
            p=self.payload();p[k]=v
            with self.assertRaises(ValueError):independent_pool(p,date(2026,12,4),min_turnover=900)
        p=self.payload();p["rows"].append(p["rows"][0])
        with self.assertRaises(ValueError):independent_pool(p,date(2026,12,4),min_turnover=900)
        p=self.payload();p["rows"][0]["symbol"]="2330"
        with self.assertRaises(ValueError):independent_pool(p,date(2026,12,4),min_turnover=900)

class ReplayTests(unittest.TestCase):
    def assumptions(self):return Assumptions(.01,2,10,10,20,1000)
    def bar(self,i,o,h,l,c):return Bar(at(i),o,h,l,c,10)
    def test_stop_first_and_explicit_cost(self):
        bars=[self.bar(0,100,101,99,100),self.bar(1,100,104,98,103)]
        r=_simulate(bars,{1:(("LONG",(PATHS[0],PATHS[1])),)},self.assumptions(),"combined")
        self.assertEqual(r["trades"],1);self.assertEqual(r["gross"],-1)
        self.assertAlmostEqual(r["cost"],.298);self.assertAlmostEqual(r["expectancy"],-1.298)
        self.assertAlmostEqual(r["realized_max_drawdown_fraction"],.001298)
    def test_gap_stop_short(self):
        bars=[self.bar(0,100,101,99,100),self.bar(1,100,100.5,99.5,100),self.bar(2,103,104,102,103)]
        r=_simulate(bars,{1:(("SHORT",(PATHS[0],)),)},self.assumptions(),"combined")
        self.assertEqual(r["gross"],-3)
    def test_conflict_and_no_trade_metrics(self):
        bars=[self.bar(0,100,101,99,100),self.bar(1,100,104,98,103)]
        r=_simulate(bars,{1:(("LONG",(PATHS[0],)),("SHORT",(PATHS[1],)))},self.assumptions(),"combined")
        self.assertEqual(r["conflict_skips"],1);self.assertEqual(r["trades"],0)
        self.assertIsNone(r["win_rate"]);self.assertIsNone(r["expectancy"])
    def test_no_duplicate_position_and_target(self):
        bars=[self.bar(0,100,101,99,100),self.bar(1,100,100.5,99.5,100),
              self.bar(2,100,103,99.5,102)]
        e={1:(("LONG",(PATHS[0],PATHS[1])),),2:(("LONG",(PATHS[1],)),)}
        r=_simulate(bars,e,self.assumptions(),"combined")
        self.assertEqual(r["trades"],1);self.assertEqual(r["gross"],2)
        self.assertEqual(r["win_rate"],1)
    def test_five_path_replay_and_final_bar_no_entry(self):
        p,d=fixture()
        # SMC event becomes visible at 145, only enter if bar 145 exists.
        r=replay(p,d,at(145),self.assumptions())
        self.assertEqual(r["per_path"][PATHS[-1]]["trades"],0)
        r=replay(p,d,at(146),self.assumptions())
        self.assertEqual(set(r["per_path"]),set(PATHS))
        self.assertEqual(r["per_path"][PATHS[-1]]["trades"],1)
        self.assertFalse(r["push_allowed"] or r["place_order"])
        p["sample"]=False
        with self.assertRaises(ValueError):replay(p,d,at(146),self.assumptions())
if __name__=="__main__":unittest.main()

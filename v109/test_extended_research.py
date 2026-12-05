import json, unittest
from hashlib import sha256
from copy import deepcopy
from datetime import timedelta
from v109.extended_patterns import ExtraRules,EXTRA_PATHS,study_extra
from v109.shared_replay import replay,Assumptions,PATHS
from v109.historical_preflight import inspect_archive
from v109.context_risk_study import visible_events,exposure,correlation
from v109.test_smc_ob_study import fixture,at

def candles(prices):
    return {"sample":True,"data":[dict(date=at(i).isoformat(),open=p,high=p+1,low=p-1,close=p,volume=10) for i,p in enumerate(prices)]}

class Extended(unittest.TestCase):
    def test_relative_both_sides_and_future(self):
        rules=ExtraRules(2,.015,4,.01)
        for side,prices in (("LONG",[100,100,100,103,104]),("SHORT",[100,100,100,97,96])):
            p=candles(prices);b=candles([100]*5)
            self.assertIn((side,EXTRA_PATHS[0]),study_extra(p,b,at(4),rules)["hypotheses"])
            p["data"][4]["close"]=p["data"][4]["open"]+.5
            self.assertIn((side,EXTRA_PATHS[0]),study_extra(p,b,at(4),rules)["hypotheses"])
            self.assertNotIn((side,EXTRA_PATHS[0]),study_extra(p,b,at(3),rules)["hypotheses"])
    def test_pullback_no_breakout_both_sides(self):
        r=ExtraRules(2,.5,4,.01)
        for side,prices in (("LONG",[100,102,104,106,105,104,105.5]),("SHORT",[100,98,96,94,95,96,94.5])):
            p=candles(prices);b=candles([100]*7)
            out=study_extra(p,b,at(7),r)
            self.assertEqual(out["hypotheses"],((side,EXTRA_PATHS[1]),))
            self.assertFalse(out["push_allowed"] or out["place_order"])
    def test_seven_path_replay_and_legacy(self):
        p,d=fixture();b=candles([100]*146);a=Assumptions(.01,2,10,0,0,1000)
        r=replay(p,d,at(146),a,benchmark=b,extra_rules=ExtraRules(2,.015,4,.01))
        self.assertEqual(set(r["per_path"]),set(PATHS+EXTRA_PATHS))
        self.assertEqual(len(r["signal_overlap"]["pairs"]),21)
        self.assertEqual(set(r["leave_one_path_out"]),set(PATHS+EXTRA_PATHS))
        self.assertEqual(replay(p,d,at(146),a)["per_path"],{k:r["per_path"][k] for k in PATHS})
        with self.assertRaises(ValueError):replay(p,d,at(146),a,benchmark=b)
        b["sample"]=False
        with self.assertRaises(ValueError):replay(p,d,at(146),a,benchmark=b,extra_rules=ExtraRules(2,.015,4,.01))

class DataContract(unittest.TestCase):
    def archive(self):
        # Constructed test bytes exercise the real-file contract; not market history.
        p=candles([100]*3);p.update(sample=False,symbol="fixture-stock",timeframe="1")
        raw=json.dumps(p).encode()
        m=dict(private_research_authorized=True,sha256=sha256(raw).hexdigest(),
            timestamp_semantics="minute_open",price_basis="unadjusted",volume_unit="lots",
            source="fixture",symbol="fixture-stock",sessions=["2026-12-04"])
        return raw,m
    def test_missing_not_imputed(self):
        raw,m=self.archive();r=inspect_archive(raw,m)
        self.assertEqual(r["observed_minutes"],3)
        self.assertEqual(r["missing_minutes_unresolved"],267)
        self.assertFalse(r["strict_continuity"] or r["real_replay_approved"])
    def test_bad_digest_and_authorization(self):
        raw,m=self.archive()
        with self.assertRaises(ValueError):inspect_archive(raw+b" ",m)
        m["private_research_authorized"]=False
        with self.assertRaises(ValueError):inspect_archive(raw,m)
    def test_duplicate_rejected(self):
        raw,m=self.archive();p=json.loads(raw);p["data"].append(p["data"][0])
        raw=json.dumps(p).encode();m["sha256"]=sha256(raw).hexdigest()
        with self.assertRaises(ValueError):inspect_archive(raw,m)

class Context(unittest.TestCase):
    def test_point_in_time(self):
        p={"sample":True,"events":[dict(id="fixture-"+str(i),kind="earnings",source="fixture",published_at=at(1).isoformat(),observed_at=at(i+2).isoformat()) for i in range(2)]}
        r=visible_events(p,at(2));self.assertEqual(r["visible_counts"],{"earnings":1})
        self.assertEqual(r["excluded_future_events"],1)
    def test_concentration_not_netting(self):
        p={"sample":True,"positions":[dict(symbol="fixture-a",sector="tech",side="LONG",notional=60),dict(symbol="fixture-b",sector="tech",side="SHORT",notional=40)]}
        r=exposure(p,equity=100,market_shock=-.2)
        self.assertEqual(r["sector_gross_fraction"],{"tech":1})
        self.assertAlmostEqual(r["uniform_shock_pnl_fraction"],-.04)
        self.assertAlmostEqual(r["all_positions_adverse_pnl_fraction"],-.2)
        self.assertFalse(r["order_allowed"])
    def test_correlation_alignment(self):
        a={"a":1,"b":2,"c":3};b={"a":-1,"b":-2,"c":-3}
        self.assertAlmostEqual(correlation(a,b,min_pairs=3)["pearson"],-1)
        self.assertIsNone(correlation(a,b,min_pairs=4)["pearson"])
        with self.assertRaises(ValueError):correlation(a,{"a":1},min_pairs=3)
if __name__=="__main__":unittest.main()

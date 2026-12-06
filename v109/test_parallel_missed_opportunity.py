import unittest
from unittest.mock import patch
from v109.parallel_candidates import parallel,ALL_PATHS
from v109.missed_opportunity import audit,AUX,SAFETY,_observations
from v109.shared_replay import Assumptions,prepare_events
from v109.independent_m1_research import build_snapshot
from v109.test_extended_research import candles
from v109.test_smc_ob_study import fixture,at
from v109.test_nine_path_robustness import context,RULE
from v109.extended_patterns import ExtraRules,EXTRA_PATHS
from v109.final_patterns import FINAL_PATHS

A=Assumptions(.01,2,10,5,5,1000)

class Parallel(unittest.TestCase):
    def test_missing_optional_context_only_affects_dependent_paths(self):
        p=candles([100,102,104,106,105,104,105.5])
        r=parallel(p,at(7),extra_rules=ExtraRules(2,.5,4,.01),final_rules=RULE)
        self.assertIn(EXTRA_PATHS[1],dict(r["hypotheses"])["LONG"])
        self.assertEqual(set(r["unavailable_context"]),{ALL_PATHS[4],EXTRA_PATHS[0],FINAL_PATHS[1]})
        self.assertFalse(r["push_allowed"] or r["place_order"])
        self.assertEqual(r["direction"],"WAIT")
    def test_invalid_reference_does_not_block_unrelated_paths(self):
        p=candles([100,102,104,106,105,104,105.5])
        r=parallel(p,at(7),benchmark=candles([100]*3),
                   extra_rules=ExtraRules(2,.5,4,.01),final_rules=RULE,
                   daily={},sector_payloads={},target_sector="fixture-a")
        self.assertIn(EXTRA_PATHS[1],dict(r["hypotheses"])["LONG"])
        self.assertEqual(r["unavailable_context"][EXTRA_PATHS[0]],"invalid_benchmark")
        self.assertEqual(r["unavailable_context"][FINAL_PATHS[1]],"invalid_sector")
        p["sample"]=False
        with self.assertRaises(ValueError):parallel(p,at(7))
    def test_full_context_matches_prior_nine_paths(self):
        p,d=fixture();ctx=context(146)
        _,events,_=prepare_events(p,d,at(146),**ctx)
        for i in (6,7,60,120,140,145):
            r=parallel(p,at(i),daily=d,**ctx)
            self.assertEqual(r["hypotheses"],events.get(i,()))
            self.assertFalse(r["unavailable_context"])

class Opportunity(unittest.TestCase):
    def test_optional_removal_never_bypasses_safety(self):
        p=candles([100+i*.1 for i in range(40)])
        good={k:True for k in AUX+SAFETY}
        rows={(1,"LONG"):{**good,"sector_alignment":False},
              (2,"LONG"):{**good,"market_alignment":False,"sector_alignment":False},
              (3,"LONG"):{**good,"risk_available":False},
              (4,"LONG"):good}
        def mock(payload,now,**kwargs):
            i=int((now-at(0)).total_seconds()/60)
            return {"hypotheses":(("LONG",(ALL_PATHS[0],ALL_PATHS[1])),) if i in (1,2,3,4,5,40) else
                    (("LONG",(ALL_PATHS[0],)),("SHORT",(ALL_PATHS[1],))) if i==6 else (),
                    "unavailable_context":{}}
        with patch("v109.missed_opportunity.parallel",side_effect=mock):
            r=audit(p,at(40),A,evidence=rows)
        self.assertEqual(r["candidate_minutes"],7)
        self.assertEqual(r["safety_blocked_minutes"],3)
        self.assertEqual(r["conflict_minutes"],1)
        self.assertEqual(r["aux_rejected_minutes"],2)
        self.assertEqual(r["aux_passed_minutes"],1)
        self.assertEqual(r["single_aux_removal"]["sector_alignment"]["additional_candidates"],1)
        self.assertEqual(r["single_aux_removal"]["market_alignment"]["additional_candidates"],0)
        self.assertEqual(r["fixed_horizon_outcomes"]["aux_rejected"][30]["observations"],2)
        self.assertEqual(r["delay_comparison"][30][5]["paired"],3)
        self.assertFalse(r["push_allowed"] or r["place_order"])
    def test_directional_excursions_and_censoring(self):
        p=candles([100,101,102,103,104,105])
        bars=build_snapshot(p,at(6)).get(1)
        long=_observations(bars,1,"LONG",A,5)
        short=_observations(bars,1,"SHORT",A,5)
        self.assertGreater(long[0],0)
        self.assertLess(short[0],0)
        self.assertAlmostEqual(long[1],5/101)
        self.assertAlmostEqual(short[2],5/101)
        self.assertIsNone(_observations(bars,1,"LONG",A,5,1))
    def test_unknown_evidence_never_passes(self):
        p,d=fixture()
        r=audit(p,at(146),A,evidence={},context={"daily":d,**context(146)})
        self.assertGreater(r["candidate_minutes"],0)
        self.assertEqual(r["parallel_without_aux"]["trades"],0)
        self.assertEqual(r["strict_aux"]["trades"],0)
        self.assertEqual(r["aux_rejected_minutes"],0)

if __name__=="__main__":unittest.main()

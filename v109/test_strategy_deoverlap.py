import unittest
from unittest.mock import Mock
from v109.strategy_deoverlap import reconcile,study
from v109.missed_opportunity import AUX,SAFETY
from v109.test_market_heat_flow import SYMBOL,RULES,meta,warrant,long_fixture,at
from v109.test_combined_runtime import NOW,bars
from v109.independent_live_observation import observe
from v108.m1_runtime import M1Runtime,Round

GOOD={k:True for k in AUX+SAFETY}

class Reconcile(unittest.TestCase):
    def test_breakout_variants_one_family_and_event(self):
        r=reconcile([("LONG",["opening_range_breakout","rolling_structure_breakout",
                  "relative_volume_breakout","heat_range","warrant_cash_flow",
                  "overnight_sell_pressure","rolling_structure_breakout"])],{"LONG":GOOD})
        e,=r["events"]
        self.assertEqual((e["raw_path_count"],e["family_count"],e["overlapping_paths"]),(6,1,5))
        self.assertTrue(e["research_candidate"])
        self.assertFalse(r["push_allowed"] or r["place_order"])
    def test_context_not_repeated_veto_but_safety_fail_closed(self):
        g=[("LONG",("bar_vwap_pullback","trend_pullback_resume"))]
        e=reconcile(g,{"LONG":{**GOOD,"market_alignment":False,"sector_alignment":None}})["events"][0]
        self.assertEqual(e["market_sector_context"],"adverse")
        self.assertTrue(e["research_candidate"])
        self.assertFalse(e["strict_aux_candidate"])
        for k in SAFETY:
            self.assertFalse(reconcile(g,{"LONG":{**GOOD,k:None}})["events"][0]["research_candidate"])
    def test_conflict_blocks_both(self):
        r=reconcile([("LONG",("heat_range",)),("SHORT",("range_mean_reversion",))],
                    {"LONG":GOOD,"SHORT":GOOD})
        self.assertTrue(r["direction_conflict"])
        self.assertFalse(any(e["research_candidate"] for e in r["events"]))
    def test_invalid_heat_does_not_block_warrant(self):
        r=study(long_fixture(),SYMBOL,at(4),evidence={"LONG":GOOD},
                heat_rules=RULES,meta={},warrant_rows=[warrant()])
        self.assertIn("heat_range",r["unavailable_context"])
        self.assertIn("warrant_cash_flow",r["events"][0]["paths"])
        r=study(long_fixture(),SYMBOL,at(4),evidence={"LONG":GOOD},
                heat_rules=RULES,meta=meta(),warrant_rows=[warrant()])
        self.assertEqual(r["events"][0]["family_count"],1)
        self.assertEqual(r["events"][0]["overlapping_paths"],1)

class Coverage(unittest.TestCase):
    def make_round(self):
        c=Mock(spec=["minute_candles"]);c.minute_candles.side_effect=lambda s:bars(s)
        g=("2026-12-08","B","private-alerts")
        o=M1Runtime(client=c,wall=lambda:NOW,monotonic=lambda:100.,grant=lambda _:g,
                    settings=lambda:None,audit=lambda *a:None,dispatch=lambda *a:None,aggregate=lambda x:x)
        o.not_before=100.
        r=Round(o,NOW,100.);r.independent_pool=tuple(str(i) for i in range(1000,1120))
        return r,g,c
    def test_three_unique_and_repeat_rotation(self):
        r,g,c=self.make_round()
        out=observe(r,g,lambda _:True,max_observations=3)
        self.assertEqual(out["independent_calls"],3)
        self.assertEqual(out["independent_valid"],3)
        self.assertEqual(out["independent_path_evaluations"],18)
        self.assertEqual(out["independent_evaluated_rolling_structure_breakout"],3)
        self.assertEqual([x.args[0] for x in c.minute_candles.call_args_list],["1000","1001","1002"])
        observe(r,g,lambda _:True,max_observations=3)
        self.assertEqual(c.minute_candles.call_args.args,("1005",))
    def test_preserve_reserve_and_authorization(self):
        r,g,c=self.make_round();r.o.times.extend([100.]*36)
        self.assertEqual(observe(r,g,lambda _:True,max_observations=3)["independent_calls"],1)
        r,g,c=self.make_round()
        self.assertEqual(observe(r,g,lambda _:c.minute_candles.call_count==0,max_observations=3)["independent_calls"],1)
    def test_transport_stop_and_small_pool(self):
        r,g,c=self.make_round();c.minute_candles.side_effect=OSError()
        self.assertEqual(observe(r,g,lambda _:True,max_observations=3)["independent_calls"],1)
        self.assertTrue(r.blocked)
        r,g,c=self.make_round();r.independent_pool=("1000",)
        self.assertEqual(observe(r,g,lambda _:True,max_observations=3)["independent_calls"],1)

if __name__=="__main__": unittest.main()

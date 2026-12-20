"""Unit/regression contracts only: no artificial market strategy report.
Mocked branch/control-flow metrics and tiny label inputs are not backtests.
"""
from datetime import date,timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch,call
import json

from v109 import r08_attribution as g
from v109 import continuation_capital_r04 as r
from v109.test_r07 import ASOF,DAYS,R,C

def b(close,low=None,high=None,volume=100):
    return SimpleNamespace(close=close,low=low if low is not None else close,
                           high=high if high is not None else close,volume=volume)

class LabelContracts(TestCase):
    def test_early_long_retest(self):
        t=r.Trigger(25,1,50,51)
        prefix=[b(50)]*25+[b(51.5,49.9),b(52,51)]
        self.assertEqual(g.early_state(prefix,t),("retest_hold","held"))
    def test_early_short_retest(self):
        t=r.Trigger(25,-1,50,49)
        prefix=[b(50)]*25+[b(48.5,high=50.1,volume=20),b(48,volume=20)]
        self.assertEqual(g.early_state(prefix,t),("retest_hold","faded"))
    def test_unretested_and_failed_paths_are_separate(self):
        t=r.Trigger(25,1,50,51)
        base=[b(50)]*25
        self.assertEqual(g.early_state(base+[b(51.2),b(52)],t)[0],"unretested_hold")
        self.assertEqual(g.early_state(base+[b(50),b(52)],t)[0],"false_break")
        self.assertEqual(g.early_state(base+[b(51),b(50.9)],t)[0],"no_continuation")
    def test_no_future_in_early_data(self):
        t=r.Trigger(25,1,50,51)
        with self.assertRaises(ValueError):
            g.early_state([b(50)]*25+[b(51.2),b(52),b(53)],t)
    def test_future_path_classification_and_horizon(self):
        t=r.Trigger(25,1,50,51)
        self.assertEqual(g.future_state([b(53)]*10,t,52),"continued")
        self.assertEqual(g.future_state([b(51)]*10,t,52),"stagnant")
        self.assertEqual(g.future_state([b(50)]+[b(53)]*9,t,52),"edge_failure")
        with self.assertRaises(ValueError):g.future_state([b(53)]*11,t,52)
        short=r.Trigger(25,-1,50,49)
        self.assertEqual(g.future_state([b(47)]*10,short,48),"continued")
        self.assertEqual(g.future_state([b(50)]+[b(47)]*9,short,48),"edge_failure")
    def test_slots_not_only_executed_trade_selection(self):
        e=SimpleNamespace(long_allowed=True,short_allowed=False)
        session=SimpleNamespace(bars=[b(52)]*260)
        item=SimpleNamespace(eligibility=e,session=session)
        long=r.Trigger(25,1,50,51);short=r.Trigger(35,-1,53,52)
        with patch.object(g,"validate_session"),patch.object(g.replay,"SLOTS",(25,35,45)),\
             patch.object(g.replay,"trigger",side_effect=[long,short,None]),\
             patch.object(g,"early_state",return_value=("retest_hold","held")) as early,\
             patch.object(g,"future_state",return_value="continued") as future:
            result=g.breakout_diagnostics([item])
        self.assertEqual(result["counts"],{"slots":3,"labeled":1,"direction_ineligible":1,"no_breakout":1})
        self.assertEqual(len(early.call_args.args[0]),27)
        self.assertEqual(len(future.call_args.args[0]),10)
        self.assertEqual(result["early_vs_later"]["retest_hold"]["n"],1)

class AttributionContracts(TestCase):
    def test_same_calendar_common_slots(self):
        dates=DAYS[:20]; a={"net_pnl":30,"trades":5,"realized_drawdown":10,"counts":{"slots":100}}
        b={**a,"net_pnl":20,"counts":{"slots":101}}
        x={d:0 for d in dates}
        with self.assertRaises(ValueError):g._contrast(a,b,x,x,dates)
        b["counts"]["slots"]=100
        with self.assertRaises(ValueError):g._contrast(a,b,x,{d:0 for d in dates[:-1]},dates)
        result=g._contrast(a,b,x,x,dates)
        self.assertEqual(result["net_delta_per_slot"],-.1)
    def run_mock(self,*,candidate=30,matched=20,stress_candidate=30,trades=100,stress_trades=100):
        dates=DAYS[:20]
        def evaluate(days,rules,capital,mode,stress):
            values={g.CONTROL:10,g.MATCHED:matched,g.CANDIDATE:candidate if stress==1 else stress_candidate}
            net=values.get(mode,15)
            m={"net_pnl":net,"trades":trades if stress==1 else stress_trades,"realized_drawdown":1,
               "counts":{"slots":1000}}
            return m,{d:net/20/100000 for d in dates}
        with patch.object(g.replay,"evaluate",side_effect=evaluate) as ev,\
             patch.object(g,"breakout_diagnostics",return_value={"mock":True}):
            result=g.block([],dates,R,C)
        self.assertEqual(ev.call_count,12)
        self.assertEqual(set(result["contrasts"]["normal"]),{x[0] for x in g.CONTRASTS})
        return result
    def test_fixed_matched_must_be_beaten(self):
        q=self.run_mock(candidate=30,matched=40)
        self.assertFalse(q["pass"])
        self.assertTrue(q["co_primary_checks"]["normal_beats_immediate"])
        self.assertFalse(q["co_primary_checks"]["normal_beats_matched_fixed"])
    def test_double_cost_gate(self):
        q=self.run_mock(stress_candidate=-1)
        self.assertFalse(q["pass"])
        self.assertFalse(q["co_primary_checks"]["double_cost_beats_cash"])
    def test_sample_gate_both_cost_scenarios(self):
        self.assertFalse(self.run_mock(stress_trades=99)["pass"])
    def test_mock_all_gates_pass_not_deployment(self):
        self.assertTrue(self.run_mock()["pass"])
        self.assertFalse(g.SAFE["deploy_allowed"])

class StageContracts(TestCase):
    def setUp(self):
        self.dategroups=(DAYS[:20],DAYS[20:40],DAYS[40:])
        self.args=("manifest","provenance",R,C,20,20,ASOF)
        self.p=patch.object(g,"freeze",return_value=("frozen",{},self.dategroups,[20]*3,[20]*3))
        self.p.start();self.addCleanup(self.p.stop)
    def test_freeze_and_bad_hash_no_read(self):
        with patch.object(g.r06,"load_block") as reader:
            self.assertEqual(g.run_stage("freeze",*self.args)["status"],"PLAN_FROZEN_NOT_RUN")
            with self.assertRaises(ValueError):
                g.run_stage("screen",*self.args,confirmed=True,plan_sha="bad",directory="local")
        reader.assert_not_called()
    def test_screen_never_reads_final_and_missing_blocks_performance(self):
        with patch.object(g.r06,"load_block",side_effect=[([],{"complete":True}),([],{"complete":False})]) as reader,\
             patch.object(g,"block") as evaluate:
            q=g.run_stage("screen",*self.args,confirmed=True,plan_sha="frozen",directory="local")
        self.assertEqual([c.args[1] for c in reader.call_args_list],[set(x) for x in self.dategroups[:2]])
        evaluate.assert_not_called();self.assertEqual(q["status"],"BLOCKED_COVERAGE")
        self.assertFalse(q["strategy_evaluated"])
    def test_final_rejects_r07_receipt_before_read(self):
        old={"policy":"R07/licensed-archive-independent-holdout-v1","status":"SCREEN_PASS"}
        with patch.object(g.r06,"load_block") as reader:
            with self.assertRaises(ValueError):
                g.run_stage("final",*self.args,confirmed=True,plan_sha="frozen",directory="local",prior=old)
        reader.assert_not_called()
    def test_final_always_review_only(self):
        receipt={"policy":g.POLICY,"plan_sha256":"frozen","stage":"screen","status":"SCREEN_PASS",
                 "strategy_evaluated":True,"deploy_allowed":False,
                 "blocks":{x:{"coverage":{"complete":True},"pass":True} for x in ("discovery","holdout")}}
        with patch.object(g.r06,"load_block",return_value=([],{"complete":True})) as reader,\
             patch.object(g,"block",return_value={"pass":True}):
            q=g.run_stage("final",*self.args,confirmed=True,plan_sha="frozen",directory="local",prior=receipt)
        self.assertEqual(reader.call_args.args[1],set(self.dategroups[-1]))
        self.assertEqual(q["status"],"INDEPENDENT_REVIEW_REQUIRED");self.assertFalse(q["deploy_allowed"])

if __name__=="__main__":
    import unittest;unittest.main()

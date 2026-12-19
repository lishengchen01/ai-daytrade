"""New hand-built counterexamples, NOT a synthetic profitability backtest."""
from datetime import date,datetime,time,timedelta
from dataclasses import replace
import unittest
from unittest.mock import patch
from contextlib import redirect_stdout
from io import StringIO
import json

from v109.attack_defense_replay import Bar,Session,Rules,TW
from v109.point_in_time_regime import InputDay,Eligibility
from v109.continuation_capital_r04 import (
    Capital,Trigger,Plan,Position,trigger,confirmation,make_plan,entry_qty,
    advance,evaluate,report,MODES,LOT
)

R=Rules(.02,4.,20,.3,20,8.,12.)
C=Capital(120000,120000,3000,2)
DAY=date(2025,2,3)
START=datetime.combine(DAY,time(9),TW)

def bar(i,c,low=None,high=None,op=None,vol=10000):
    o=c if op is None else op
    return Bar(START+timedelta(minutes=i),o,max(o,c)+.02 if high is None else high,
               min(o,c)-.02 if low is None else low,c,vol)

def scenario(kind="continue",sym="1234",short=False,allowed=True):
    # The hand-designed paths isolate a single breakout or reversal rather
    # than sample a presumed market distribution.
    bs=[bar(i,50) for i in range(260)]
    vals=[50.10,50.13,50.16,50.16] if kind=="continue" else [50.10,49.99,50.12,50.12]
    for i,c in enumerate(vals,24):bs[i]=bar(i,c,op=vals[i-25] if i>24 else 50)
    for i in range(28,260):bs[i]=bar(i,vals[-1])
    if short:
        bs=[replace(b,open=100-b.open,high=100-b.low,low=100-b.high,close=100-b.close) for b in bs]
    e=Eligibility(sym,DAY,"TWSE",START-timedelta(hours=1),allowed,allowed)
    return InputDay(e,Session(tuple(bs),()))

class R04(unittest.TestCase):
    def test_trigger_long_short_mirror_and_past_only(self):
        for short,d in ((False,1),(True,-1)):
            x=scenario(short=short);t=trigger(x.session.bars[:25],25)
            self.assertEqual(t.side,d)
            self.assertEqual(t,trigger(x.session.bars[:25],25))
            self.assertEqual(confirmation(x.session.bars[:27],t),"continuation")
    def test_trigger_and_plan_reject_wrong_cutoff(self):
        bs=scenario().session.bars;t=trigger(bs[:25],25)
        with self.assertRaises(ValueError):trigger(bs[:26],25)
        with self.assertRaises(ValueError):make_plan(bs[:28],t,R,"confirm_structure")
    def test_false_break_not_saved_by_later_recovery(self):
        x=scenario("false");t=trigger(x.session.bars[:25],25)
        self.assertEqual(confirmation(x.session.bars[:27],t),"false_break")
        self.assertEqual(confirmation(scenario("false",short=True).session.bars[:27],
                        trigger(scenario("false",short=True).session.bars[:25],25)),"false_break")
    def test_confirmation_rejects_early_and_future(self):
        x=scenario();t=trigger(x.session.bars[:25],25)
        for n in (25,26,28,260):
            with self.assertRaises(ValueError):confirmation(x.session.bars[:n],t)
    def test_no_follow_through(self):
        x=scenario();t=trigger(x.session.bars[:25],25)
        p=x.session.bars[:25]+(bar(25,50.06),bar(26,50.08))
        self.assertEqual(confirmation(p,t),"no_continuation")
    def test_structure_stop_cap(self):
        x=scenario();bs=x.session.bars;t=trigger(bs[:25],25)
        p=make_plan(bs[:27],t,R,"confirm_structure")
        self.assertIsNotNone(p);self.assertLess(p.stop,t.edge)
        self.assertIsNone(make_plan(bs[:27],t,replace(R,atr_cap=.1),"confirm_structure"))
    def test_delayed_plan_does_not_use_stale_quote_or_expand_cap(self):
        x=scenario();bs=x.session.bars;t=trigger(bs[:25],25)
        p=make_plan(bs[:27],t,R,"confirm_fixed")
        self.assertAlmostEqual(p.common,t.ref*R.stop_fraction)
        self.assertAlmostEqual(p.stop,bs[26].close-p.common)
        self.assertGreater(evaluate([x],R,C,"confirm_fixed")[0]["trades"],0)
    def test_older_resistance_caps_target(self):
        x=scenario();bs=list(x.session.bars)
        bs[4]=bar(4,50,high=50.2)
        # construct crossing at a later time for older levels
        bs[34]=bar(34,50.19,high=50.195);bs[35]=bar(35,50.19);bs[36]=bar(36,50.19)
        t=Trigger(35,1,50.18,50.19)
        p=make_plan(bs[:37],t,R,"confirm_structure")
        self.assertAlmostEqual(p.target,50.2)
    def test_reject_above_100_and_unaffordable(self):
        p=Plan(99,103,102,2,1)
        self.assertEqual(entry_qty(100.01,p,1,R,C,120000,1)[1],"price")
        p=Plan(49,52,51,1,1)
        self.assertEqual(entry_qty(50,p,1,R,C,49999,1)[1],"capital_or_lot")
        self.assertEqual(entry_qty(50,p,1,R,C,50000,1)[1],"capital_or_lot")
        self.assertEqual(entry_qty(50,p,1,R,C,50100,1)[0],LOT)
    def test_adverse_chase_and_doubled_cost(self):
        p=Plan(49,52,51,1,1)
        self.assertEqual(entry_qty(50.1,p,1,R,C,120000,1)[1],"risk_or_chase")
        tight=Plan(49.8,50.4,50.2,.2,.2)
        fees=replace(R,min_net_rr=.65)
        self.assertGreater(entry_qty(50,tight,1,fees,C,120000,1)[0],0)
        self.assertEqual(entry_qty(50,tight,1,fees,C,120000,2)[1],"cost_or_chase")
    def test_simultaneous_stop_target_stop_first_gap(self):
        for d in (1,-1):
            p=Position(25,d,50,50-d,50+2*d,50+d,1,1,1000,1000)
            b=bar(25,50,low=47,high=53,op=50-2*d)
            fills=advance(p,b,(b,)*26,"confirm_scale",R,1)
            self.assertEqual(fills[0][2],"stop")
            self.assertLess(fills[0][1],-2000);self.assertEqual(p.qty,0)
    def test_trail_applies_next_bar_and_never_widens(self):
        p=Position(25,1,50,49,54,51,1,1,1000,1000)
        b=bar(27,51.5,low=50.7,high=51.6)
        prefix=(bar(0,50),)*25+(bar(25,51.1,low=50.5),
                    bar(26,51.2,low=50.8),b)
        self.assertEqual(advance(p,b,prefix,"confirm_trail",R,1),[])
        self.assertAlmostEqual(p.stop,50.5)
        b2=bar(28,50.2,low=50.1,op=50.3)
        self.assertEqual(advance(p,b2,prefix+(b2,),"confirm_trail",R,1)[0][2],"stop")
    def test_scale_whole_lots_and_full_exit_fallback(self):
        for qty in (1000,2000,3000):
            p=Position(25,1,50,49,52,51,1,1,qty,qty)
            b=bar(25,51.2,high=51.3,low=50.9)
            f=advance(p,b,(b,)*26,"confirm_scale",R,1)
            self.assertEqual(sum(x[0] for x in f),0 if qty==1000 else 1000)
            self.assertEqual(p.qty,qty if qty==1000 else qty-1000)
    def test_fee_accounting_per_leg_and_no_double_charge(self):
        p=Position(25,1,50,49,52,51,1,1,2000,2000)
        b=bar(25,52,low=50,high=52)
        f=advance(p,b,(b,)*26,"confirm_scale",R,1)
        self.assertEqual([x[2] for x in f],["partial","target"])
        expected=3000-1000*(50*.0008+51*.0012)-1000*(50*.0008+52*.0012)
        self.assertAlmostEqual(p.net,expected);self.assertEqual(p.qty,0)
    def test_shared_budget_simultaneous_no_reuse_and_determinism(self):
        xs=[scenario(sym="1234"),scenario(sym="5678")]
        c=Capital(51000,51000,2500,2)
        a,_=evaluate(xs,R,c,"immediate_fixed")
        b,_=evaluate(list(reversed(xs)),R,c,"immediate_fixed")
        self.assertEqual(a,b);self.assertEqual(a["counts"]["entries"],1)
        self.assertEqual(a["counts"]["capital_or_lot"],1)
        self.assertLessEqual(a["peak_reserved_gross"],c.gross_cap)
    def test_historical_eligibility_and_equal_opportunity_denominator(self):
        a=scenario(allowed=False);b=scenario("false")
        for mode in MODES:
            m,_=evaluate([a,scenario("false",sym="5678")],R,C,mode)
            self.assertEqual(m["counts"]["slots"],44)
            self.assertGreater(m["counts"]["eligibility_excluded"],0)
        m,_=evaluate([b],R,C,"confirm_fixed")
        self.assertEqual(m["counts"]["confirmation_false_break"],1)
        self.assertEqual(m["trades"],0)
    def test_time_exit_and_gap_loss_not_capped(self):
        p=Position(25,1,50,49,52,51,1,1,1000,1000)
        b=bar(259,50.1)
        self.assertEqual(advance(p,b,(b,)*260,"confirm_fixed",R,1)[0][2],"time")
    def test_private_runner_blocks_without_explicit_authorization(self):
        from v109.private_history_r04 import main
        output=StringIO()
        with patch("sys.argv",["r04","--manifest","not_read.csv"]),redirect_stdout(output):
            self.assertEqual(main(),2)
        self.assertEqual(json.loads(output.getvalue())["stage"],"preflight")
    def test_private_runner_quality_only_retains_no_raw_rows(self):
        from types import SimpleNamespace,ModuleType
        from contextlib import nullcontext
        import sys
        from v109.private_history_r04 import main
        e=scenario().eligibility
        q={"complete_coverage":True,"usable_symbol_days":1,"raw_saved":False}
        modules={}
        for name in ("v108","v108.shadow_loop","v108.key_store","v1071","v1071.fugle"):
            modules[name]=ModuleType(name)
        modules["v108.shadow_loop"]._WindowsSingleton=lambda:nullcontext()
        modules["v108.shadow_loop"].read_settings=lambda:None
        modules["v108.key_store"].load_key=lambda:"mock_key_not_real"
        modules["v1071.fugle"].FugleClient=lambda **_:object()
        out=StringIO()
        with patch.dict(sys.modules,modules),patch("sys.platform","win32"),patch("sys.argv",[
            "r04","--manifest","mock.csv","--quality-only","--confirm-authorized-point-in-time",
            "--confirm-all-other-api-clients-stopped"]),patch("v109.private_history_r04.off_hours",return_value=True),patch(
            "v109.private_history_r04.read_manifest",return_value={(e.symbol,e.day):e}),patch(
            "v109.private_history_r04.clock.sleep"),patch("v109.private_history_r04.retrieve",return_value=([scenario()],q)),redirect_stdout(out):
            self.assertEqual(main(),0)
        result=json.loads(out.getvalue())
        self.assertEqual(result["status"],"QUALITY_ONLY");self.assertEqual(result["coverage"],q)
        self.assertNotIn("mock_key",out.getvalue());self.assertNotIn(e.symbol,out.getvalue())
    def test_real_report_blocks_missing_or_tiny_sample(self):
        self.assertEqual(report([],R,C,{"complete_coverage":False},20,20)["status"],"BLOCKED_INCOMPLETE_COVERAGE")
        z=report([scenario()],R,C,{"complete_coverage":True},20,20)
        self.assertEqual(z["status"],"BLOCKED_SAMPLE_OR_SPLIT")
        self.assertFalse(z["deploy_allowed"]);self.assertFalse(z["place_order"])

if __name__=="__main__":unittest.main()

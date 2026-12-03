import unittest
from datetime import timedelta
from v109.test_scanner_coverage_candidate import FakeClient,NOW,DAY
from v109.observation_alert_study import study
from v108.signal_bridge import prepare_private_push_payloads

def fixture(direction=1):
    c=FakeClient(direction=direction)
    s="9999"
    q=c.quote(s); bars=c.minute_candles(s)
    ctx=dict(sample=True,trading_date=DAY,is_trade_day=True,verified_at=NOW.isoformat(),
             source="fixture",eligibility_source="fixture",market_direction=direction,
             sector_directions={s:direction},eligibility={s:dict(date=DAY,buy_then_sell=True,sell_then_buy=True)},
             licensed_private_use=True)
    q["sample"]=bars["sample"]=True
    return [s,q,bars,10000,ctx,NOW]

def near(direction=1):
    x=fixture(direction)
    for bar in x[2]["data"]:
        for k in ("open","high","low","close"):
            bar[k]=100+(bar[k]-100)*.25
        if bar["volume"]==300:bar["volume"]=70
    # Keep breakout bar only; no retest.
    x[2]["data"]=x[2]["data"][:6]
    x[1]["closePrice"]=100+direction*1.5
    x[1]["avgPrice"]=100+direction*.9
    return x

class ObservationTests(unittest.TestCase):
    def test_a_priority(self):
        for d in (-1,1):
            self.assertEqual(study(*fixture(d),prior_change=3)["study_tier"],"A")
    def test_b_priority_and_wider_prior(self):
        self.assertEqual(study(*fixture(),prior_change=1.5)["study_tier"],"B")
    def test_c_both_directions_without_retest(self):
        for d in (-1,1):
            r=study(*near(d),prior_change=3)
            self.assertEqual(r["study_tier"],"C")
            self.assertEqual(r["study_side"],"LONG" if d==1 else "SHORT")
            self.assertEqual(r["direction"],"WAIT")
            self.assertFalse(r["push_allowed"])
            self.assertFalse(r["place_order"])
            self.assertFalse(r["trade_action_enabled"])
            self.assertEqual(prepare_private_push_payloads([r],now=NOW,allow_balanced=True),[])
    def test_hard_gates_never_relaxed(self):
        for mutate in (
            lambda x:x[4].update(licensed_private_use=False),
            lambda x:x[4].update(is_trade_day=False),
            lambda x:x[4].update(market_direction=0),
            lambda x:x[4]["sector_directions"].update({x[0]:0}),
            lambda x:x[4]["eligibility"][x[0]].update(sell_then_buy=False),
            lambda x:x[4].update(verified_at=(NOW-timedelta(seconds=91)).isoformat()),
            lambda x:x[1]["lastTrade"].update(time=int((NOW-timedelta(seconds=91)).timestamp()*1e6)),
            lambda x:x[1].update(avgPrice=x[1]["closePrice"]),
            lambda x:x[1].update(isTrial=True),
            lambda x:x[2]["data"].pop(0),
        ):
            x=near(-1);mutate(x)
            self.assertEqual(study(*x,prior_change=3)["study_tier"],"NONE")
    def test_c_needs_completed_breakout_and_current_hold(self):
        x=near();x[2]["data"].pop()
        self.assertEqual(study(*x,prior_change=3)["study_tier"],"NONE")
        x=near();x[1]["closePrice"]=101; x[1]["avgPrice"]=100.5
        self.assertEqual(study(*x,prior_change=3)["study_tier"],"NONE")
    def test_floor_and_real_data_rejected(self):
        x=near();x[3]=499
        self.assertEqual(study(*x,prior_change=3)["study_tier"],"NONE")
        self.assertEqual(study(*near(),prior_change=1.4)["study_tier"],"NONE")
        x=near();x[1]["sample"]=False
        with self.assertRaises(ValueError):study(*x,prior_change=3)
if __name__=="__main__":unittest.main()

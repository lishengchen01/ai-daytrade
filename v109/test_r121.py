import unittest
from datetime import date,timedelta
from v109 import r121_paired_replay as x
D=x.DAYS[0];S=x.SYMBOLS[0];T=x._minute(D,25)
def fixtures(side="LONG",market=True,sector=True,setup=True):
    return ({**{k:True for k in x.SAFETY},
             "market_alignment":market,"sector_alignment":sector},
            {k:setup and k=="direct_breakout" for k in x.PATHS})
def bars(entry=50.,high=50.5,low=49.5):
    return {T+timedelta(minutes=i):(entry,high,low,entry) for i in range(1,x.HORIZON+1)}
def pair(market=True,sector=True,side="LONG"):
    return {(S,T,"LONG"):fixtures("LONG",market,sector,side=="LONG"),
            (S,T,"SHORT"):fixtures("SHORT",market,sector,side=="SHORT")}
def report(events,b=None):
    return x.compare(events,{(S,D):bars() if b is None else b},groups=((D,),()))
def pack():
    p={"schema":x.SCHEMA,"sample":False,"attestations":{k:True for k in x.ATTEST},"events":[],"sessions":[]}
    for (s,slot,side),(flags,paths) in pair().items():
        p["events"].append({"symbol":s,"slot":slot.isoformat(),"side":side,
          "evidence_known_at":slot.isoformat(),"evidence":flags,"paths":paths})
    p["sessions"].append({"symbol":S,"date":D.isoformat(),"rows":[
        {"date":t.isoformat(),"open":b[0],"high":b[1],"low":b[2],"close":b[3],"volume":1}
        for t,b in bars().items()]})
    return p
class Replay(unittest.TestCase):
    def test_frozen_plan(self):
        p=x.plan();self.assertEqual(p["screen_event_opportunities"],6720)
        self.assertEqual([len(d) for d in p["screen_dates"]],[20,20])
        self.assertNotIn("2026-11-03",str(p))
    def test_all_modes_same_outcome(self):
        m=report(pair())["blocks"]["discovery"]["modes"]
        self.assertEqual({v["normal"]["mean_net_r"] for v in m.values()},{m["strict_both"]["normal"]["mean_net_r"]})
        self.assertEqual(m["strict_both"]["normal"]["evaluated_events"],1)
    def test_sector_veto_isolated(self):
        m=report(pair(sector=False))["blocks"]["discovery"]["modes"]
        self.assertEqual(m["strict_both"]["context_rejected"],1)
        self.assertEqual(m["sector_only"]["context_rejected"],1)
        self.assertEqual(m["market_only"]["admitted"],1)
        self.assertEqual(m["context_descriptive"]["admitted"],1)
    def test_market_veto_isolated(self):
        m=report(pair(market=False))["blocks"]["discovery"]["modes"]
        self.assertEqual(m["market_only"]["context_rejected"],1)
        self.assertEqual(m["sector_only"]["admitted"],1)
    def test_unknown_context_no_returns(self):
        r=report(pair(sector=None))
        self.assertEqual(r["status"],"BLOCKED_PAIRED_EVIDENCE_INCOMPLETE")
        self.assertIsNone(r["blocks"]["discovery"]["modes"]["context_descriptive"]["normal"])
    def test_hard_safety_never_bypassed(self):
        e=pair();e[S,T,"LONG"][0]["risk_verified"]=False
        r=report(e)
        self.assertEqual(r["blocks"]["discovery"]["counts"]["hard_safety_reject"],1)
        self.assertEqual(r["blocks"]["discovery"]["modes"]["context_descriptive"]["normal"]["evaluated_events"],0)
    def test_missing_future_not_skipped(self):
        b=bars();b.pop(T+timedelta(minutes=29))
        r=report(pair(),b);self.assertEqual(r["status"],"BLOCKED_PAIRED_EVIDENCE_INCOMPLETE")
        self.assertIsNone(r["blocks"]["discovery"]["modes"]["strict_both"]["normal"])
    def test_missing_opposite_path(self):
        e=pair();e[S,T,"SHORT"][1]["direct_breakout"]=None
        r=report(e);self.assertEqual(r["status"],"BLOCKED_PAIRED_EVIDENCE_INCOMPLETE")
    def test_direction_conflict(self):
        e=pair();e[S,T,"SHORT"][1]["direct_breakout"]=True
        r=report(e)
        self.assertEqual(r["blocks"]["discovery"]["counts"]["direction_conflict"],2)
        self.assertEqual(r["blocks"]["discovery"]["modes"]["strict_both"]["normal"]["evaluated_events"],0)
    def test_both_hit_stop_first_long(self):
        reason,res=x.outcome(T,"LONG",bars(high=53.,low=48.))
        self.assertEqual(reason,"STOP");self.assertLess(res[0],-1.)
    def test_both_hit_stop_first_short(self):
        reason,res=x.outcome(T,"SHORT",bars(high=52.,low=47.))
        self.assertEqual(reason,"STOP");self.assertLess(res[0],-1.)
    def test_adverse_open_gap(self):
        b=bars();b[T+timedelta(minutes=2)]=(47.,48.,46.,47.)
        reason,res=x.outcome(T,"LONG",b)
        self.assertEqual(reason,"STOP");self.assertLess(res[0],-3.)
    def test_target_and_cost_stress(self):
        reason,res=x.outcome(T,"LONG",bars(high=53.))
        self.assertEqual(reason,"TARGET");self.assertGreater(res[0],res[1])
        self.assertLess(res[0],2.)
    def test_price_limit_on_entry(self):
        self.assertEqual(x.outcome(T,"LONG",bars(entry=101.,high=102.,low=100.))[0],"ENTRY_ABOVE_CAP")
    def test_pack_valid_fixture(self):
        ev,bs=x.parse_pack(pack(),(D,),(S,),(25,))
        self.assertEqual(len(ev),2);self.assertEqual(len(bs),1)
    def test_future_evidence_rejected(self):
        p=pack();p["events"][0]["evidence_known_at"]=(T+timedelta(minutes=1)).isoformat()
        with self.assertRaises(ValueError):x.parse_pack(p,(D,),(S,),(25,))
    def test_missing_opportunity_rejected(self):
        p=pack();p["events"].pop()
        with self.assertRaises(ValueError):x.parse_pack(p,(D,),(S,),(25,))
    def test_extra_final_session_rejected(self):
        p=pack();p["sessions"].append({"symbol":S,"date":"2026-11-03","rows":[]})
        with self.assertRaises(ValueError):x.parse_pack(p,(D,),(S,),(25,))
    def test_duplicate_event_rejected(self):
        p=pack();p["events"].append(p["events"][0])
        with self.assertRaises(ValueError):x.parse_pack(p,(D,),(S,),(25,))
    def test_unconfirmed_provenance_rejected(self):
        p=pack();p["attestations"]["point_in_time_market_and_sector_membership"]=False
        with self.assertRaises(ValueError):x.parse_pack(p,(D,),(S,),(25,))
    def test_no_deployment_or_actual_fills(self):
        r=report(pair())
        self.assertFalse(r["deploy_allowed"]);self.assertFalse(r["actual_fill_model"])
        self.assertFalse(r["portfolio_performance_measured"])
        self.assertFalse(r["actual_account_costs_confirmed"])
if __name__=="__main__":unittest.main()

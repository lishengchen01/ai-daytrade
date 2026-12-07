import unittest
from unittest.mock import patch,Mock
from datetime import timedelta
from v108.m1_runtime import M1Runtime,Round,minute
from v109.etf_live_observation import observe_payload,observe_round,approved_etf
from v109.test_scanner_coverage_candidate import NOW
from v108.test_local_dispatch import PrivateDispatchTests

def payload(s,slot,side=1):
    start=slot.replace(hour=9,minute=0)
    n=int((slot-start).total_seconds()/60)
    data=[dict(date=(start+timedelta(minutes=i)).isoformat(),open=100,high=101,low=99,close=100,volume=100) for i in range(n)]
    data[-1].update(high=104 if side==1 else 101,low=99 if side==1 else 96,close=104 if side==1 else 96)
    return dict(symbol=s,date=slot.date().isoformat(),exchange="TWSE",timeframe="1",data=data)

class Observation(unittest.TestCase):
    def make(self):
        self.now=NOW.replace(day=7);self.t=100.;self.g=("2026-12-07","B","private-alerts")
        c=Mock(spec=["minute_candles"])
        c.minute_candles.side_effect=lambda s:payload(s,minute(self.now))
        self.client=c
        self.owner=M1Runtime(client=c,wall=lambda:self.now,monotonic=lambda:self.t,
           grant=lambda _:self.g,settings=lambda:None,audit=lambda *a,**kw:None,
           dispatch=lambda *a,**kw:None,aggregate=lambda x:x)
        self.owner.not_before=self.t
        return Round(self.owner,minute(self.now),self.t)
    def test_independent_directions_and_invalid_data(self):
        r=self.make()
        for s,m in (("00631L",1),("00632R",-1)):
            for side in (1,-1):
                x=observe_payload(payload(s,r.slot,side),s,r.slot)
                self.assertEqual(x["etf_bias"],"LONG" if side==1 else "SHORT")
                self.assertEqual(x["implied_market_exposure"],"UP" if m*side==1 else "DOWN")
                self.assertFalse(x["push_allowed"] or x["place_order"])
        p=payload("00631L",r.slot);p["data"].pop(0)
        with self.assertRaises(ValueError):observe_payload(p,"00631L",r.slot)
    def test_off_and_spare_capacity(self):
        r=self.make()
        self.assertFalse(observe_round(r,self.g,lambda _:False)["etf_observation_enabled"])
        self.client.minute_candles.assert_not_called()
        o=observe_round(r,self.g,lambda _:True)
        self.assertEqual(o["etf_observation_calls"],2)
        self.assertEqual(o["etf_observation_valid"],2)
        self.assertEqual(r.requests,2)
        self.assertNotIn("00631L",str(o))
        self.assertNotIn("LONG",str(o))
        r=self.make();self.owner.times.extend([self.t]*37)
        o=observe_round(r,self.g,lambda _:True)
        self.assertEqual(o["etf_observation_skipped"],2)
        self.client.minute_candles.assert_not_called()
    def test_failure_isolated_and_no_transport_retry(self):
        r=self.make()
        self.client.minute_candles.side_effect=[{},payload("00632R",r.slot)]
        o=observe_round(r,self.g,lambda _:True)
        self.assertEqual(o["etf_observation_invalid"],1)
        self.assertEqual(o["etf_observation_valid"],1)
        r=self.make();self.client.minute_candles.side_effect=RuntimeError("fixture")
        o=observe_round(r,self.g,lambda _:True)
        self.assertEqual(o["etf_observation_transport_stop"],1)
        self.assertEqual(o["etf_observation_calls"],1)
        self.assertEqual(self.client.minute_candles.call_count,1)
    def test_dispatch_before_optional_observation(self):
        self.make();order=[]
        self.owner.audit=lambda *a,**kw:{"status":"completed","verified_signals":[]}
        self.owner.dispatch=lambda *a,**kw:order.append("dispatch") or {"notifications_sent":1}
        def observe(r,g):
            order.append("etf");raise ValueError("fixture")
        with patch("v109.etf_live_observation.observe_round",side_effect=observe):
            o=self.owner.tick()
        self.assertEqual(order,["dispatch","etf"])
        self.assertEqual(o["status"],"completed")
        self.assertEqual(o["notifications_sent"],1)
    def test_owner_marker_is_day_specific(self):
        import tempfile,json
        from pathlib import Path
        r=self.make()
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"etf.json"
            self.assertFalse(approved_etf(self.now,p))
            p.write_text(json.dumps(dict(schema="etf-m1-observe-v1",trading_date="2026-12-07",mode="shadow-only",owner_approved=True)))
            self.assertTrue(approved_etf(self.now,p))
            self.assertFalse(approved_etf(self.now+timedelta(days=1),p))

class DispatchCounts(unittest.TestCase):
    def test_duplicate_and_provider_failure_counters(self):
        f=PrivateDispatchTests("test_true_local_optin_and_subscriber_required");f.setUp()
        try:
            f._write_config();f._prepare_local_device()
            first=f._dispatch(delivery=lambda p:0)
            second=f._dispatch(delivery=lambda p:1)
            self.assertEqual(first["push_provider_not_accepted"],1)
            self.assertEqual(second["push_skip_reserved_or_sent"],1)
            self.assertEqual(second["attempted_alerts"],0)
        finally:f.doCleanups()

if __name__=="__main__":unittest.main()

import io,json,tempfile,unittest
from pathlib import Path
from datetime import timedelta
from unittest.mock import patch
from v1071.fugle import FugleClient
from v108.m1_runtime import M1Runtime,approved_session
from v109.test_scanner_coverage_candidate import NOW
class EarlyTrial(unittest.TestCase):
    def test_date_and_profile_scope(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"marker";n=NOW.replace(day=4)
            c=dict(schema="m1-v109-one-session",enabled=True,trading_date="2026-12-04",profile="B",mode="private-alerts",exchange_session_confirmed=True,owner_approved=True)
            p.write_text(json.dumps(c));self.assertEqual(approved_session(n,p),("2026-12-04","B","private-alerts"))
            for key,value in (("profile","A"),("mode","shadow"),("owner_approved",False)):
                p.write_text(json.dumps(dict(c,**{key:value})));self.assertIsNone(approved_session(n,p))
            p.write_text(json.dumps(c));self.assertIsNone(approved_session(n+timedelta(days=1),p))
    def test_native_three_clean_rounds_then_live_and_failure_reset(self):
        now=NOW.replace(day=4)-timedelta(minutes=1);mono=0.;sent=[];bad=False
        c=FugleClient(key="fixture")
        def audit(r,**kw):
            r.minute_candles("9999")
            return {"status":"completed","verified_signals":[{}],"diagnostics":{}}
        def dispatch(r,**kw):
            self.assertTrue(kw["release_guard"]());sent.append(1)
            return dict(push_mode="fixture",push_ready_count=1,attempted_alerts=0,notifications_sent=0)
        def http(*a,**kw):
            if bad:raise TimeoutError("fixture")
            start=now.replace(hour=9,minute=0,second=0,microsecond=0)
            n=int((now-start).total_seconds()//60)
            return io.BytesIO(json.dumps(dict(symbol="9999",date="2026-12-04",timeframe="1",data=[dict(date=(start+timedelta(minutes=i)).isoformat(),open=100,high=101,low=99,close=100,volume=1) for i in range(n)])).encode())
        r=M1Runtime(client=c,wall=lambda:now,monotonic=lambda:mono,grant=lambda _:("2026-12-04","B","private-alerts"),settings=lambda:None,audit=audit,dispatch=dispatch,aggregate=lambda x:x)
        with patch("v1071.fugle.time.monotonic",side_effect=lambda:mono),patch("v1071.fugle.urllib.request.urlopen",side_effect=http):
            for i in range(4):
                now+=timedelta(minutes=1);mono+=60
                o=r.tick();self.assertEqual(o["status"],"m1_early_observation" if i<3 else "completed")
            self.assertEqual(len(sent),1)
            bad=True;now+=timedelta(minutes=1);mono+=60
            self.assertEqual(r.tick()["m1_early_clean"],0)
            bad=False;now+=timedelta(minutes=1);mono+=60
            self.assertEqual(r.tick()["status"],"m1_early_observation");self.assertEqual(len(sent),1)
    def test_unmeasured_transport_never_releases(self):
        n=NOW.replace(day=4);t=[0.]
        c=FugleClient(key="fixture",transport=lambda _: {})
        r=M1Runtime(client=c,wall=lambda:n,monotonic=lambda:t[0],grant=lambda _:("2026-12-04","B","private-alerts"),settings=lambda:None,audit=lambda x,**kw:{"status":"completed","verified_signals":[{}]},dispatch=lambda *a,**kw:self.fail("unsafe release"),aggregate=lambda x:x)
        t[0]=60;self.assertEqual(r.tick()["status"],"m1_early_measurement_blocked")
if __name__=="__main__":unittest.main()

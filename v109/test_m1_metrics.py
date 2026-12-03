import io,json,unittest,urllib.error
from datetime import timedelta
from unittest.mock import patch
from v1071.fugle import FugleClient,MarketDataError
from v108.m1_runtime import M1Runtime
from v108.m1_metrics import round_metrics
from v109.test_scanner_coverage_candidate import NOW

class Clock:
    def __init__(self):self.t=0.;self.w=NOW-timedelta(seconds=60)
    def advance(self,n):self.t+=n;self.w+=timedelta(seconds=n)
class TestMetrics(unittest.TestCase):
    def test_real_native_path_cross_minute_budget(self):
        c=Clock();client=FugleClient(key="fixture-key")
        with patch("v1071.fugle.time.monotonic",side_effect=lambda:c.t),patch("v1071.fugle.urllib.request.urlopen",side_effect=lambda *a,**k:io.BytesIO(b"{}")) as send:
            for _ in range(30):client.quote("9999")
            c.advance(10)
            for _ in range(15):client.quote("9999")
            c.advance(50)
            for _ in range(30):client.quote("9999")
            with self.assertRaises(MarketDataError):client.quote("9999")
            m=client.request_metrics()
            self.assertEqual((m["rolling_peak"],m["reservations"],m["budget_denials"],m["urlopen_calls"]),(45,75,1,75))
            self.assertEqual(send.call_count,75)
            c.advance(10);client.quote("9999")
            self.assertEqual(client.request_metrics()["rolling_peak"],45)
    def test_native_failure_and_elapsed(self):
        c=Clock();client=FugleClient(key="fixture-key")
        def fail(*a,**k):
            c.advance(3)
            raise urllib.error.HTTPError("https://example.invalid",429,"fixture",{},None)
        with patch("v1071.fugle.time.monotonic",side_effect=lambda:c.t),patch("v1071.fugle.urllib.request.urlopen",side_effect=fail):
            with self.assertRaises(MarketDataError):client.quote("9999")
        m=client.request_metrics()
        self.assertEqual((m["http_failures"],m["max_call_ms"],m["urlopen_calls"]),(1,3000,1))
    def test_native_json_error_counted(self):
        client=FugleClient(key="fixture-key")
        with patch("v1071.fugle.urllib.request.urlopen",return_value=io.BytesIO(b"not json")):
            with self.assertRaises(ValueError):client.quote("9999")
        self.assertEqual(client.request_metrics()["http_failures"],1)
    def test_custom_transport_is_unmeasured(self):
        c=FugleClient(key="fixture-key",transport=lambda _: {})
        c.quote("9999")
        self.assertIsNone(c.request_metrics())
        self.assertFalse(round_metrics(None,None,1,1,1)["native_metrics_available"])
    def test_round_metrics_no_leaks_and_counter_reset(self):
        c=FugleClient(key="fixture-key");before=c.request_metrics()
        after=dict(before,reservations=2,urlopen_calls=2,rolling_peak=2)
        o=round_metrics(before,after,1500,2,2)
        self.assertTrue(o["native_counts_consistent"])
        self.assertNotIn("fixture-key",json.dumps(o))
        self.assertFalse(round_metrics(after,before,1,0,2)["native_metrics_available"])
        self.assertFalse(round_metrics(before,dict(after,secret="x"),1,2,2)["native_metrics_available"])
        self.assertFalse(round_metrics(before,after,1,1,1)["native_counts_consistent"])
    def test_runtime_uses_native_client_and_real_elapsed_fixture(self):
        c=Clock();client=FugleClient(key="fixture-key")
        delays=iter((1.25,1.25,.25,.25))
        def send(*a,**k):
            c.advance(next(delays));return io.BytesIO(b"{}")
        def audit(r,**kw):
            r.quote("9999");r.quote("9998")
            return {"status":"completed","diagnostics":{},"verified_signals":[]}
        r=M1Runtime(client=client,wall=lambda:c.w,monotonic=lambda:c.t,
            grant=lambda _:("fixture","B","shadow"),settings=lambda:None,
            audit=audit,dispatch=lambda *a,**k:self.fail("shadow dispatched"),aggregate=lambda x:x)
        with patch("v1071.fugle.time.monotonic",side_effect=lambda:c.t),patch("v1071.fugle.urllib.request.urlopen",side_effect=send):
            c.advance(60);a=r.tick()
            self.assertEqual(a["status"],"m1_shadow_completed")
            m=a["m1_measurement"]
            self.assertEqual((m["round_elapsed_ms"],m["native_urlopen_calls"],m["native_peak_60s_session"]),(2500,2,2))
            self.assertTrue(m["native_counts_consistent"])
            self.assertEqual(a["notifications_sent"],0)
            c.advance(57.5);b=r.tick()
            self.assertEqual(b["m1_measurement"]["native_urlopen_calls"],2)
            self.assertEqual(b["m1_measurement"]["native_peak_60s_session"],3)
            self.assertNotIn("9999",json.dumps(b["m1_measurement"]))
    def test_late_round_metrics_retained(self):
        c=Clock();client=FugleClient(key="fixture-key")
        def send(*a,**k):
            c.advance(51);return io.BytesIO(b"{}")
        r=M1Runtime(client=client,wall=lambda:c.w,monotonic=lambda:c.t,grant=lambda _:("fixture","B","shadow"),
            settings=lambda:None,audit=lambda x,**kw:x.quote("9999"),
            dispatch=lambda *a,**k:self.fail("late dispatched"),aggregate=lambda x:x)
        with patch("v1071.fugle.time.monotonic",side_effect=lambda:c.t),patch("v1071.fugle.urllib.request.urlopen",side_effect=send):
            c.advance(60);o=r.tick()
            self.assertEqual(o["status"],"blocked_or_error")
            self.assertEqual(o["m1_measurement"]["round_elapsed_ms"],51000)
            self.assertEqual(o["m1_measurement"]["native_urlopen_calls"],1)
            self.assertEqual(o["notifications_sent"],0)
if __name__=="__main__":unittest.main()

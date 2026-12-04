import io,unittest
from datetime import timedelta
from unittest.mock import patch
from v1071.fugle import FugleClient
from v108.m1_runtime import M1Runtime,Round,Blocked,minute
from v109.test_scanner_coverage_candidate import NOW

class PacingTests(unittest.TestCase):
    def make(self):
        self.now=NOW.replace(day=4);self.t=100.;self.waits=[];self.grant=("2026-12-04","B","private-alerts")
        self.c=FugleClient(key="fixture")
        self.r=M1Runtime(client=self.c,wall=lambda:self.now,monotonic=lambda:self.t,grant=lambda _:self.grant,
            settings=lambda:None,audit=lambda *a,**kw:None,dispatch=lambda *a,**kw:self.fail("unexpected dispatch"),
            aggregate=lambda x:x,sleeper=self.advance)
        self.r.not_before=self.t
        return Round(self.r,minute(self.now),self.t)
    def advance(self,sec):
        self.waits.append(sec);self.t+=sec;self.now+=timedelta(seconds=sec)
    def fill(self,t,logical=None):
        self.c._request_times.extend([t]*45)
        self.r.times.extend([t if logical is None else logical]*45)
    def test_expiring_native_and_logical_windows_pace_without_exceeding(self):
        q=self.make();self.fill(43,42.9)
        with patch("v1071.fugle.time.monotonic",side_effect=lambda:self.t),patch("v1071.fugle.urllib.request.urlopen",return_value=io.BytesIO(b"{}")) as net:
            q.quote("9999")
            self.assertEqual(net.call_count,1)
            self.assertGreaterEqual(sum(self.waits),3)
            self.assertLess(sum(self.waits),3.1)
            self.assertLessEqual(len(self.c._request_times),45)
            self.assertLessEqual(len(self.r.times),45)
            self.assertFalse(q.blocked)
            self.assertEqual(q.requests,1)
    def test_no_headroom_fails_closed_without_request(self):
        q=self.make();self.fill(52)
        with patch("v1071.fugle.urllib.request.urlopen") as net:
            with self.assertRaises(Blocked):q.quote("9999")
            net.assert_not_called()
        self.assertEqual(q.block_reason,"rolling_budget_no_headroom")
        self.assertEqual(self.waits,[])
    def test_revocation_during_wait(self):
        q=self.make();self.fill(43)
        def revoke(sec):
            self.advance(sec);self.grant=None
        self.r.sleeper=revoke
        with patch("v1071.fugle.urllib.request.urlopen") as net:
            with self.assertRaises(Blocked):q.quote("9999")
            net.assert_not_called()
        self.assertEqual(q.block_reason,"budget_wait_interrupted")
    def test_near_deadline_no_sleep(self):
        q=self.make();self.advance(37);self.waits.clear();self.fill(80)
        with patch("v1071.fugle.urllib.request.urlopen") as net:
            with self.assertRaises(Blocked):q.quote("9999")
            net.assert_not_called()
        self.assertEqual(self.waits,[])
    def test_round_cap_preserved(self):
        q=self.make();q.requests=45
        with patch("v1071.fugle.urllib.request.urlopen") as net:
            with self.assertRaises(Blocked):q.quote("9999")
            net.assert_not_called()
        self.assertEqual(q.block_reason,"round_budget")
if __name__=="__main__":unittest.main()

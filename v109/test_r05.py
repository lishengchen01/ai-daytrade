"""Interface/guard tests only: no historical performance fixtures."""
import unittest
from unittest.mock import patch
from contextlib import contextmanager
from datetime import datetime, timedelta, date
from v109 import r05_quality_probe as q
from v109 import r05_out_of_sample as o

@contextmanager
def free(): yield

@contextmanager
def busy(): raise q.Blocked("SCANNER_BUSY"); yield

NOW=lambda:datetime(2026,12,19,9,tzinfo=q.TW)

def test_payload():
    # Schema-only in-memory fixture; never used to evaluate strategy.
    start=datetime(2026,12,18,9,tzinfo=q.TW)
    return dict(symbol="1101",exchange="TWSE",timeframe="1",sort="asc",
                data=[dict(date=(start+timedelta(minutes=i)).isoformat(),
                           open=10,high=10,low=10,close=10,volume=1) for i in range(260)])

class Probe(unittest.TestCase):
    def opts(self):
        return dict(now=NOW,guard=free,present=lambda:True,key_reader=lambda:self.fail("key read"),
                    request=lambda *a:self.fail("request"),sleep=lambda t:None)
    def test_default_readiness_only(self):
        self.assertEqual(q.run(False,False,**self.opts())["status"],"DIAGNOSIS_READY")
    def test_busy_no_request(self):
        kw=self.opts();kw["guard"]=busy
        self.assertEqual(q.run(True,True,**kw)["reason"],"SCANNER_BUSY")
    def test_confirmation(self):
        self.assertEqual(q.run(True,False,**self.opts())["reason"],"EXPLICIT_CONFIRMATION_REQUIRED")
    def test_market_window(self):
        kw=self.opts();kw["now"]=lambda:datetime(2026,12,18,10,tzinfo=q.TW)
        self.assertEqual(q.run(True,True,**kw)["reason"],"OUTSIDE_ALLOWED_WINDOW")
    def test_quality_missing(self):
        p=test_payload();p["data"].pop()
        self.assertEqual(q.quality(p,"1101")["missing"],1)
    def test_quality_duplicate(self):
        p=test_payload();p["data"].append(p["data"][-1])
        self.assertFalse(q.quality(p,"1101")["usable"])
    def test_quality_sample(self):
        p=test_payload();p["sample"]=True
        self.assertFalse(q.quality(p,"1101")["usable"])
    def test_complete(self):
        kw=self.opts();kw["key_reader"]=lambda:"mock"
        calls=[]
        def req(s,k):
            calls.append(s);p=test_payload();p["symbol"]=s;return p
        kw["request"]=req
        res=q.run(True,True,**kw)
        self.assertEqual(calls,list(q.SYMBOLS));self.assertEqual(res["observed_bars"],520)
        self.assertFalse(res["strategy_evaluated"])
        self.assertFalse(res["raw_saved"])
    def test_transport_stop(self):
        kw=self.opts();kw["key_reader"]=lambda:"mock"
        def req(*a):raise q.Blocked("HTTP_429")
        kw["request"]=req
        self.assertEqual(q.run(True,True,**kw)["requests_attempted"],1)

class Gate(unittest.TestCase):
    def test_no_final_before_screen(self):
        with patch.object(o,"load_block",side_effect=AssertionError("must not load")):
            with self.assertRaises(ValueError):
                o.evaluate_stage("final","x",{},((),(),()),".",None,None)
    def test_screen_excludes_final(self):
        groups=([date(2026,1,1)],[date(2026,2,1)],[date(2026,3,1)])
        with patch.object(o,"load_block",return_value=([1],{"complete":True})) as load:
            with patch.object(o,"block",return_value={"pass":True}):
                r=o.evaluate_stage("screen","x",{},groups,".",None,None)
        self.assertEqual(r["status"],"SCREEN_PASS")
        self.assertEqual([x.args[1] for x in load.call_args_list],[set(v) for v in groups[:2]])
        self.assertFalse(r["deploy_allowed"])
    def test_coverage_failure(self):
        with patch.object(o,"load_block",return_value=([],{"complete":False})):
            r=o.evaluate_stage("screen","x",{},((),(),()),".",None,None)
        self.assertEqual(r["status"],"BLOCKED_COVERAGE")
        self.assertFalse(r["deploy_allowed"])

if __name__=="__main__":unittest.main()

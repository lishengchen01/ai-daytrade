import unittest, os, tempfile, json
from pathlib import Path
from datetime import timedelta
from unittest.mock import patch
from v109.test_scanner_coverage_candidate import FakeClient,NOW,DAILY,CFG
from v1071.scanner import scan_real
from v108.signal_bridge import prepare_private_push_payloads,OBSERVATION_CHECKS
from v108.local_dispatch import _reserve_attempt
from v108.coverage_release import observation_allowed

class Early(FakeClient):
    def quote(self,s):
        q=super().quote(s)
        if s not in ("IX0001","9001","9002"):
            q["closePrice"]=100+self.direction*1.5
            q["avgPrice"]=100+self.direction*.9
        return q
    def minute_candles(self,s):
        r=super().minute_candles(s)
        for b in r["data"]:
            for k in ("open","high","low","close"): b[k]=100+(b[k]-100)*.25
            if b["volume"]==300:b["volume"]=70
        r["data"]=r["data"][:6]
        return r

class Pipeline(unittest.TestCase):
    def scan(self,c,**kw):
        with patch.dict(os.environ,{"FUGLE_PRIVATE_USE_CONFIRMED":"YES"}):
            return scan_real(dict(CFG,observation_private_use_confirmed=True),client=c,now=NOW,daily=DAILY,clock=lambda:NOW,coverage_slot=0,balanced=True,**kw)[0]
    def test_c_both_directions_and_bridge(self):
        for d in (1,-1):
            c=Early(direction=d)
            self.assertEqual(self.scan(Early(direction=d)),[])
            out=self.scan(c,observation=True)
            self.assertEqual(len(out),2)
            self.assertLessEqual(len(c.calls),45)
            self.assertTrue(all(x["strategy_profile"]=="C" and set(x["checks"])==OBSERVATION_CHECKS for x in out))
            self.assertEqual(prepare_private_push_payloads(out,now=NOW,allow_balanced=True),[])
            p=prepare_private_push_payloads(out,now=NOW,allow_balanced=True,allow_observation=True)
            self.assertEqual(len(p),2)
            self.assertTrue(all(x["type"]=="strategy-observation" and x["signalId"].endswith(":C") for x in p))
            self.assertEqual(prepare_private_push_payloads(out,now=NOW+timedelta(seconds=91),allow_balanced=True,allow_observation=True),[])
            for k in OBSERVATION_CHECKS:
                x=dict(out[0],checks=dict(out[0]["checks"],**{k:False}))
                self.assertEqual(prepare_private_push_payloads([x],now=NOW,allow_balanced=True,allow_observation=True),[])
    def test_a_priority_and_sector_block(self):
        a=self.scan(FakeClient(),observation=True)
        self.assertTrue(a and all(x.get("strategy_profile","A")=="A" for x in a))
        self.assertEqual(self.scan(Early(sector_fail=True),observation=True),[])
    def test_marker_independent_and_expired(self):
        with tempfile.TemporaryDirectory() as td:
            b=Path(td)/"b";c=Path(td)/"c";dt=NOW.replace(day=4)
            b.write_text(json.dumps(dict(schema="balanced-v109-one-session",enabled=True,trading_date="2026-12-04")))
            self.assertFalse(observation_allowed(dt,c,b))
            cfg=dict(schema="observation-v109-one-session",enabled=True,trading_date="2026-12-04",observation_scope_confirmed=True,phone_label_verified=True)
            c.write_text(json.dumps(cfg));self.assertTrue(observation_allowed(dt,c,b))
            self.assertFalse(observation_allowed(dt+timedelta(days=1),c,b))
            cfg["phone_label_verified"]=False
            c.write_text(json.dumps(cfg));self.assertFalse(observation_allowed(dt,c,b))
    def test_reservation_c_then_strong_and_never_repeat(self):
        with tempfile.TemporaryDirectory() as td:
            db=Path(td)/"test.db"
            c=dict(type="strategy-observation",signalId="2026-12-01:9999:LONG_CONDITIONS:C")
            a=dict(type="strategy-signal",signalId=c["signalId"][:-2])
            self.assertTrue(_reserve_attempt(c,db_path=db,now=NOW))
            self.assertFalse(_reserve_attempt(c,db_path=db,now=NOW))
            self.assertTrue(_reserve_attempt(a,db_path=db,now=NOW))
            a2=dict(type="strategy-signal",signalId="2026-12-01:9998:LONG_CONDITIONS")
            c2=dict(type="strategy-observation",signalId=a2["signalId"]+":C")
            self.assertTrue(_reserve_attempt(a2,db_path=db,now=NOW))
            self.assertFalse(_reserve_attempt(c2,db_path=db,now=NOW))
if __name__=="__main__":unittest.main()

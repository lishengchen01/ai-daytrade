"""Synthetic integration using actual scanner/audit and existing bridge.
No real keys, data, Apple network, or orders.
"""
import unittest,tempfile,json
from pathlib import Path
from datetime import timedelta
from v109.test_scanner_coverage_candidate import AffordableMixin,FakeClient,NOW,DAILY
from v1071.audit_live import audit_once
from v108.m1_runtime import M1Runtime,approved_session,closed_bars
from v108.signal_bridge import prepare_private_push_payloads

class Complete(FakeClient):
    def minute_candles(self,s):
        r=super().minute_candles(s)
        for i in range(7,60):
            p=105.5 if self.direction==1 else 94.5
            r["data"].append(dict(date=NOW.replace(hour=9,minute=i).isoformat(),open=p,high=p+.1,low=p-.1,close=p,volume=100))
        return r

class AffordableComplete(AffordableMixin, Complete):
    pass

class TestRuntime(unittest.TestCase):
    def make(self,client=None,mode="shadow",profile="B"):
        self.now=NOW-timedelta(seconds=60);self.t=0;self.g=(NOW.date().isoformat(),profile,mode);self.sent=[]
        def audit(c,**kw):return audit_once(c,daily=DAILY,**kw)
        def dispatch(r,**kw):
            self.assertTrue(kw.pop("release_guard")())
            self.sent.extend(prepare_private_push_payloads(r["verified_signals"],**kw))
            return dict(push_mode="FIXTURE_ONLY",push_ready_count=len(self.sent),attempted_alerts=0,notifications_sent=0)
        self.client=client or Complete()
        self.r=M1Runtime(client=self.client,wall=lambda:self.now,monotonic=lambda:self.t,
            grant=lambda _:self.g,settings=lambda:None,audit=audit,dispatch=dispatch,aggregate=lambda x:x)
    def advance(self,n):self.t+=n;self.now+=timedelta(seconds=n)
    def test_actual_audit_shadow_and_private_bridge_both_sides(self):
        for d in (-1,1):
            self.make(Complete(direction=d));self.advance(60)
            o=self.r.tick();self.assertEqual(o["status"],"m1_shadow_completed")
            self.assertEqual(o["qualified_count"],5);self.assertEqual(self.sent,[])
            self.assertEqual(self.r.tick()["status"],"already_evaluated")
            self.make(AffordableComplete(direction=d),"private-alerts");self.advance(60)
            o=self.r.tick();self.assertEqual(o["qualified_count"],5)
            self.assertEqual(len(self.sent),5);self.assertTrue(all(p["strategyProfile"]=="B" for p in self.sent))
            self.assertTrue(all(p["direction"]==("LONG_CONDITIONS" if d==1 else "SHORT_CONDITIONS") for p in self.sent))
            self.assertEqual(o["requests"],len(self.client.calls));self.assertLessEqual(o["requests"],45)
    def test_missing_closed_bar_blocked(self):
        self.make(FakeClient(),"private-alerts");self.advance(60);o=self.r.tick()
        self.assertEqual(o["qualified_count"],0);self.assertGreater(o["m1_missing_or_invalid"],0);self.assertEqual(self.sent,[])
    def test_current_bar_removed_and_duplicate_blocked(self):
        x=Complete().minute_candles("1000")
        x["data"].append(dict(date=NOW.isoformat(),open=999,high=999,low=999,close=999,volume=999))
        self.assertEqual(len(closed_bars(x,"1000",NOW)["data"]),60)
        x["data"].append(x["data"][0])
        with self.assertRaises(ValueError):closed_bars(x,"1000",NOW)
    def test_revocation_after_audit_blocks(self):
        self.make(mode="private-alerts");self.advance(60);old=self.r.audit
        def revoke(*args,**kw):
            out=old(*args,**kw);self.g=None;return out
        self.r.audit=revoke
        self.assertEqual(self.r.tick()["status"],"blocked_or_overrun");self.assertEqual(self.sent,[])
    def test_failure_cooldown_and_no_partial_dispatch(self):
        class Fail(Complete):
            def minute_candles(self,s):raise RuntimeError("fixture transport failed")
        self.make(Fail(),"private-alerts");self.advance(60)
        self.assertEqual(self.r.tick()["status"],"blocked_or_overrun");self.assertEqual(self.sent,[])
        self.advance(30);self.assertEqual(self.r.tick()["status"],"already_evaluated")
    def test_independent_shadow_same_data_and_no_order_admission(self):
        class Cross(Complete):
            def minute_candles(self,s):
                x=super().minute_candles(s)
                x["data"][-1].update(high=107.1,close=107.)
                return x
        self.make(Cross(),"shadow");self.advance(60)
        o=self.r.tick()
        self.assertEqual(o["status"],"m1_shadow_completed")
        self.assertEqual(o["gate_counts"]["M1獨立結構突破研究"],5)
        self.assertEqual(o["gate_counts"]["M1研究方向及資格核對通過"],5)
        self.assertEqual(o["gate_counts"]["M1研究未取得成本帳戶禁止核准"],5)
        self.assertEqual(self.sent,[])
        self.make(Cross(),"private-alerts");self.advance(60)
        self.assertNotIn("M1獨立結構突破研究",self.r.tick()["gate_counts"])
    def test_dispatch_release_guard_rechecks(self):
        from v108.test_local_dispatch import PrivateDispatchTests
        f=PrivateDispatchTests("test_true_local_optin_and_subscriber_required")
        f.setUp()
        try:
            f._write_config();f._prepare_local_device()
            from unittest.mock import Mock
            send=Mock(return_value=1)
            out=f._dispatch(delivery=send,release_guard=lambda:False)
            self.assertEqual(out["attempted_alerts"],0);send.assert_not_called()
            calls=iter((True,True,False))
            out=f._dispatch(delivery=send,release_guard=lambda:next(calls))
            self.assertEqual(out["attempted_alerts"],0);send.assert_not_called()
        finally:f.doCleanups()
    def test_marker_guards_and_dec4_protection(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"m1.json";now=NOW.replace(day=7)
            c=dict(schema="m1-v109-one-session",enabled=True,trading_date="2026-12-07",
                   profile="B",mode="shadow",exchange_session_confirmed=True,owner_approved=True)
            p.write_text(json.dumps(c));self.assertEqual(approved_session(now,p),("2026-12-07","B","shadow"))
            self.assertIsNone(approved_session(now+timedelta(days=1),p))
            c["trading_date"]="2026-12-04";p.write_text(json.dumps(c))
            self.assertIsNone(approved_session(NOW.replace(day=4),p))
            c["trading_date"]="2026-12-07";c["owner_approved"]=False;p.write_text(json.dumps(c))
            self.assertIsNone(approved_session(now,p))
if __name__=="__main__":unittest.main()

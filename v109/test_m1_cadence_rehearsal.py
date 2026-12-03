"""Offline actual scanner adapter and synthetic time/transport regression."""
import os
import unittest
from datetime import timedelta
from unittest.mock import patch
from v109.test_scanner_coverage_candidate import FakeClient,NOW,DAILY,CFG
from v1071.scanner import scan_real
from v109.m1_cadence_rehearsal import M1Rehearsal,BudgetBlocked

class Clock:
    def __init__(self):self.t=0.;self.wall=NOW-timedelta(seconds=60)
    def advance(self,n):self.t+=n;self.wall+=timedelta(seconds=n)

class Client:
    def __init__(self,clock):self.clock=clock;self.calls=[]
    def quote(self,s):self.calls.append((self.clock.t,s));return {}
    def ticker(self,s):return self.quote(s)
    def minute_candles(self,s):return self.quote(s)
    def tickers(self,**kw):
        self.calls.append((self.clock.t,"group"))
        return {"date":self.clock.wall.date().isoformat(),"data":[{"symbol":"9999"}]}

def setup(scan,client=None,clock=None):
    c=clock or Clock();t=client or Client(c)
    r=M1Rehearsal(transport=t,monotonic=lambda:c.t,wall_clock=lambda:c.wall,scan=scan,sample=True)
    return c,t,r

class CadenceTests(unittest.TestCase):
    def test_warmup_and_one_minute_no_catchup(self):
        c,t,r=setup(lambda x,n:[x.quote("9999")])
        self.assertEqual(r.tick()["status"],"warmup_or_cooldown")
        c.advance(60);self.assertEqual(r.tick()["status"],"completed_fixture")
        self.assertEqual(r.tick()["status"],"already_evaluated_or_clock_rollback")
        c.advance(180);self.assertEqual(r.tick()["requests"],1)
        self.assertEqual(len(t.calls),2)
        c.wall-=timedelta(minutes=1)
        self.assertEqual(r.tick()["status"],"already_evaluated_or_clock_rollback")
    def test_sliding_limit_across_round_boundary(self):
        def scan(x,n):
            for i in range(30):x.quote("9999")
            c.advance(10)
            for i in range(15):x.quote("9999")
            return []
        c,t,r=setup(scan);c.advance(60)
        self.assertEqual(r.tick()["requests"],45)
        c.advance(50) # next minute, the last 15 still count
        o=r.tick()
        self.assertEqual(o["status"],"completed_fixture")
        # At +10 seconds all old reservations expire; 45 again permissible.
        self.assertTrue(all(sum(a<=b<a+60 for b,_ in t.calls)<=45 for a,_ in t.calls))
    def test_no_46th_and_failed_round_discarded(self):
        def scan(x,n):
            for _ in range(46):
                try:x.quote("9999")
                except BudgetBlocked:pass
            return ["should never qualify"]
        c,t,r=setup(scan);c.advance(60);o=r.tick()
        self.assertEqual((o["status"],o["requests"],o["fixture_qualified_count"]),("blocked_or_overrun",45,0))
        self.assertEqual(len(t.calls),45)
    def test_round_end_late_result_not_accepted(self):
        def scan(x,n):
            x.quote("9999");c.advance(51)
            return ["late"]
        c,t,r=setup(scan);c.advance(60)
        self.assertEqual(r.tick()["status"],"blocked_or_overrun")
    def test_transport_failure_cooldown(self):
        c=Clock()
        class Fail(Client):
            def quote(self,s):
                self.calls.append((self.clock.t,s))
                raise RuntimeError("fixture 429")
        def scan(x,n):
            for _ in range(3):
                try:x.quote("9999")
                except BudgetBlocked:pass
            return []
        c,t,r=setup(scan,Fail(c),c);c.advance(60)
        self.assertEqual(r.tick()["requests"],1)
        c.advance(59);self.assertEqual(r.tick()["status"],"already_evaluated_or_clock_rollback")
        c.advance(1);self.assertEqual(r.tick()["requests"],1)
    def test_group_cache_only_same_round_and_fresh_prices(self):
        def scan(x,n):
            for _ in range(2):
                x.tickers(industry="01",exchange="TWSE")
                x.quote("9999");x.ticker("9999");x.minute_candles("9999")
            return []
        c,t,r=setup(scan);c.advance(60)
        a=r.tick();c.advance(60);b=r.tick()
        self.assertEqual((a["requests"],a["group_reuses"],b["requests"],b["group_reuses"]),(7,1,7,1))
    def test_actual_scanner_fixture_with_no_push(self):
        def scan(x,n):
            with patch.dict(os.environ,{"FUGLE_PRIVATE_USE_CONFIRMED":"YES"}):
                return scan_real(CFG,client=x,now=n,daily=DAILY,clock=lambda:c.wall,coverage_slot=0,balanced=True)[0]
        c=Clock();t=FakeClient();c,t,r=setup(scan,t,c);c.advance(60)
        o=r.tick()
        self.assertEqual(o["status"],"completed_fixture")
        self.assertEqual(o["fixture_qualified_count"],5)
        self.assertEqual(o["requests"],len(t.calls))
        self.assertGreater(o["group_reuses"],0)
        self.assertFalse(o["push_allowed"])
        self.assertNotIn("symbol",o)
    def test_sample_and_market_boundary(self):
        with self.assertRaises(ValueError):M1Rehearsal(transport=None,monotonic=lambda:0,wall_clock=lambda:NOW,scan=None,sample=False)
        c,t,r=setup(lambda x,n:[]);c.advance(60)
        c.wall=c.wall.replace(hour=13,minute=20,second=1)
        self.assertEqual(r.tick()["status"],"outside_session")
        self.assertEqual(t.calls,[])
if __name__=="__main__":unittest.main()

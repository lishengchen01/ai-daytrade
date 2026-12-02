"""Synthetic clocks and fixtures; no live data."""
import unittest
import time
from datetime import datetime,timedelta
from v1071.strategy import TW
from v108.signal_bridge import REQUIRED_CHECKS
from v109.integration_lab.retention_gate import EphemeralCandidateGate

NOW=datetime(2026,11,30,10,0,tzinfo=TW)
def audit(now=NOW, ages=(10,)):
    return dict(status="completed",verified_signals=[
        dict(symbol=str(9900+i),direction="LONG_CONDITIONS",
             at=(now-timedelta(seconds=age)).isoformat(),
             sample=False,checks={k:True for k in REQUIRED_CHECKS})
        for i,age in enumerate(ages)])
class FakeTimer:
    def __init__(self,seconds,fn):
        self.seconds,self.fn,self.cancelled=seconds,fn,False
    def start(self): pass
    def cancel(self): self.cancelled=True
    def fire(self): self.fn()
class GateTests(unittest.TestCase):
    def setUp(self):
        self.w,self.m,self.timers=NOW,100,[]
        def factory(seconds,fn):
            t=FakeTimer(seconds,fn);self.timers.append(t);return t
        self.g=EphemeralCandidateGate(wall=lambda:self.w,monotonic=lambda:self.m,timer_factory=factory)
        self.addCleanup(self.g.close)
        self.epoch=self.g.authorize(retention_verified=True,private_read_verified=True)
    def ingest(self,a=None,**kw):
        return self.g.ingest(a if a is not None else audit(self.w),epoch=self.epoch,
                             **dict(trading_day_verified=True,data_health_verified=True,**kw))
    def read(self,**kw):
        args=dict(epoch=self.epoch,owner_verified=True,read_allowed=True,
                  trading_day_verified=True,data_health_verified=True);args.update(kw)
        return self.g.read(**args)
    def advance(self,s):
        self.w+=timedelta(seconds=s);self.m+=s
    def test_default_deny(self):
        g=EphemeralCandidateGate();self.addCleanup(g.close)
        self.assertIsNone(g.authorize(retention_verified=True))
        self.assertEqual(g.ingest(audit(),epoch=None),"authorization_blocked")
        self.assertEqual(g.read(epoch=None)["status"],"authorization_blocked")
    def test_distinct_read_and_owner(self):
        self.ingest()
        for k in ("owner_verified","read_allowed"):
            self.assertEqual(self.read(**{k:False})["status"],"authorization_blocked")
        self.assertEqual(len(self.read()["candidates"]),1)
    def test_expire_without_read(self):
        self.ingest()
        self.assertEqual(self.timers[-1].seconds,80)
        self.advance(80);self.timers[-1].fire()
        self.assertEqual(self.g._buffer._signals,())
        self.assertEqual(self.read()["status"],"scan_stale")
    def test_earliest_signal(self):
        self.ingest(audit(ages=(10,50)))
        self.assertEqual(self.timers[-1].seconds,40)
        self.advance(40);self.timers[-1].fire()
        self.assertEqual(self.g._buffer._signals,())
    def test_read_cannot_extend(self):
        self.ingest();first=self.read()["candidates"][0]["expiresAt"]
        self.advance(20)
        self.assertEqual(self.read()["candidates"][0]["expiresAt"],first)
        self.assertEqual(len(self.timers),1)
        self.advance(60);self.assertEqual(self.read()["status"],"scan_stale")
    def test_revoke_and_late_ingest(self):
        self.ingest();self.g.revoke()
        self.assertEqual(self.g._buffer._signals,())
        self.assertEqual(self.read()["status"],"authorization_blocked")
        self.assertEqual(self.ingest(),"authorization_blocked")
    def test_old_epoch_cannot_replace_new(self):
        old=self.epoch;self.ingest()
        self.epoch=self.g.authorize(retention_verified=True,private_read_verified=True)
        self.ingest()
        self.assertEqual(self.g.ingest(audit(),epoch=old),"authorization_blocked")
        self.assertEqual(self.read(epoch=old)["status"],"authorization_blocked")
        self.assertEqual(len(self.read()["candidates"]),1)
    def test_old_timer_cannot_clear_replacement(self):
        self.ingest();old=self.timers[-1];self.advance(5);self.ingest()
        old.fire()
        self.assertTrue(old.cancelled);self.assertEqual(len(self.read()["candidates"]),1)
    def test_early_timer_rearms(self):
        self.ingest();self.advance(1);self.timers[-1].fire()
        self.assertEqual(self.timers[-1].seconds,79)
        self.assertEqual(len(self.read()["candidates"]),1)
    def test_wall_backwards(self):
        self.ingest();self.w-=timedelta(seconds=1)
        self.assertEqual(self.read()["status"],"scan_stale")
    def test_monotonic_backwards(self):
        self.ingest();self.m-=1
        self.assertEqual(self.read()["status"],"scan_stale")
    def test_wall_forward(self):
        self.ingest();self.w+=timedelta(seconds=81)
        self.assertEqual(self.read()["status"],"scan_stale")
    def test_monotonic_deadline(self):
        self.ingest();self.m+=80
        self.assertEqual(self.read()["status"],"scan_stale")
    def test_health_loss_clears(self):
        self.ingest()
        self.assertEqual(self.read(data_health_verified=False)["status"],"data_blocked")
        self.assertEqual(self.g._buffer._signals,())
        self.assertEqual(self.read()["status"],"data_blocked")
    def test_session_end(self):
        self.w=NOW.replace(hour=13,minute=19,second=50)
        self.ingest()
        self.assertEqual(self.timers[-1].seconds,10)
        self.advance(10);self.timers[-1].fire()
        self.assertEqual(self.read()["status"],"scan_stale")
    def test_empty_and_api_failure_differ(self):
        self.assertEqual(self.ingest(audit(ages=())),"no_candidates")
        self.assertEqual(self.read()["status"],"no_candidates")
        self.assertEqual(self.ingest(dict(status="api_error")),"scan_unavailable")
        self.assertEqual(self.read()["status"],"scan_unavailable")
    def test_timer_failure_clears(self):
        def bad(*args): raise RuntimeError("synthetic failure")
        self.g._factory=bad
        self.assertEqual(self.ingest(),"retention_timer_failed")
        self.assertEqual(self.g._buffer._signals,())
    def test_close_is_terminal(self):
        self.ingest();self.g.close()
        self.assertIsNone(self.g.authorize(retention_verified=True,private_read_verified=True))
        self.assertEqual(self.read()["status"],"authorization_blocked")
    def test_actual_timer_eviction(self):
        start=time.monotonic()
        g=EphemeralCandidateGate(wall=lambda:NOW+timedelta(seconds=time.monotonic()-start))
        self.addCleanup(g.close)
        e=g.authorize(retention_verified=True,private_read_verified=True)
        self.assertEqual(g.ingest(audit(ages=(89.5,)),epoch=e,trading_day_verified=True,data_health_verified=True),"qualified_read_only")
        limit=time.monotonic()+3
        while g._buffer._signals and time.monotonic()<limit:time.sleep(.025)
        self.assertEqual(g._buffer._signals,())
        self.assertEqual(g._state,"scan_stale")

    def minimal(self,**kw):
        args=dict(epoch=self.epoch,owner_verified=True,read_allowed=True,
                  trading_day_verified=True,data_health_verified=True)
        args.update(kw)
        return self.g.read_minimal(**args)
    def test_minimal_three_fields_and_original_time(self):
        self.ingest(audit(ages=(10,50)))
        r=self.minimal()
        self.assertEqual(r["remaining_ms"],40000)
        self.assertEqual(set(r),{"schema","status","candidates","remaining_ms","approved_lots","order_allowed"})
        for row in r["candidates"]:
            self.assertEqual(set(row),{"symbol","direction","issuedAt"})
        self.assertEqual(r["candidates"][0]["issuedAt"],(NOW-timedelta(seconds=10)).isoformat())
        self.assertFalse(r["order_allowed"]);self.assertEqual(r["approved_lots"],0)
    def test_minimal_monotonic_and_wall_never_extend(self):
        self.ingest();self.m+=70
        self.assertEqual(self.minimal()["remaining_ms"],10000)
        self.m+=10
        self.assertEqual(self.minimal()["status"],"scan_stale")
        self.assertFalse(self.minimal()["candidates"])
    def test_minimal_revocation_and_separate_grants(self):
        self.ingest()
        for kw in (dict(owner_verified=False),dict(read_allowed=False),dict(epoch=None)):
            r=self.minimal(**kw)
            self.assertEqual(r["status"],"authorization_blocked")
            self.assertEqual(r["remaining_ms"],0);self.assertFalse(r["candidates"])
        self.g.revoke();self.assertEqual(self.minimal()["status"],"authorization_blocked")
    def test_minimal_direction_and_unavailable_distinct(self):
        self.ingest()
        self.assertEqual(self.minimal(direction="short")["status"],"no_candidates")
        self.assertEqual(self.minimal(direction="invalid")["status"],"invalid_direction")
        self.ingest(dict(status="api_error"))
        self.assertEqual(self.minimal()["status"],"scan_unavailable")
    def test_minimal_health_loss(self):
        self.ingest()
        self.assertEqual(self.minimal(data_health_verified=False)["status"],"data_blocked")
        self.assertFalse(self.minimal()["candidates"])

if __name__=="__main__":unittest.main()

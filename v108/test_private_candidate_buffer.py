"""Synthetic test fixtures only; no private data or network."""
import unittest
from datetime import datetime, timedelta
from v1071.strategy import TW
from v108.signal_bridge import REQUIRED_CHECKS
from v108.private_candidate_buffer import PrivateCandidateBuffer

class CandidateBufferTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 11, 30, 10, 0, tzinfo=TW)
        self.buf = PrivateCandidateBuffer()
        self.signal = {"symbol":"2330", "direction":"LONG_CONDITIONS",
                       "at":(self.now-timedelta(seconds=10)).isoformat(),
                       "sample":False, "checks":{k:True for k in REQUIRED_CHECKS},
                       "price":12345, "account":"must-not-export"}
        self.audit = {"status":"completed","verified_signals":[self.signal]}
        self.grants = dict(retention_allowed=True,trading_day_verified=True,
                           data_health_verified=True)
        self.readgrants = dict(self.grants,owner_verified=True,read_allowed=True)
    def ingest(self, audit=None, **kw):
        self.buf.ingest(self.audit if audit is None else audit,
                        now=self.now, **dict(self.grants,**kw))
    def read(self, now=None, **kw):
        return self.buf.read(now=now or self.now, **dict(self.readgrants,**kw))
    def test_default_off(self):
        self.buf.ingest(self.audit,now=self.now)
        self.assertEqual(self.read()["status"],"not_connected")
        self.assertEqual(self.buf.read(now=self.now)["candidates"],[])
    def test_minimal_payload_and_fixed_expiry(self):
        self.ingest()
        result=self.read()
        self.assertEqual(result["status"],"qualified_read_only")
        item,=result["candidates"]
        self.assertEqual(item["issuedAt"],self.signal["at"])
        self.assertEqual(item["expiresAt"],(self.now+timedelta(seconds=80)).isoformat())
        self.assertNotIn("price",item)
        self.assertNotIn("account",item)
        self.assertFalse(item["order_allowed"])
        self.assertEqual(item["approved_lots"],0)
        self.assertEqual(self.read(now=self.now+timedelta(seconds=20))["candidates"][0],item)
    def test_owner_and_separate_read_permission_required(self):
        self.ingest()
        for flag in ("owner_verified","read_allowed"):
            self.assertEqual(self.read(**{flag:False})["status"],"authorization_blocked")
            self.assertEqual(self.read(**{flag:False})["candidates"],[])
    def test_revoked_retention_clears(self):
        self.ingest()
        self.assertEqual(self.read(retention_allowed=False)["status"],"authorization_blocked")
        self.assertEqual(self.read()["status"],"not_connected")
    def test_expired_signal_not_renewed(self):
        self.ingest()
        self.assertEqual(self.read(now=self.now+timedelta(seconds=81))["status"],"scan_stale")
        self.assertFalse(self.read(now=self.now+timedelta(seconds=82))["candidates"])
    def test_wrong_session_and_unverified_day(self):
        self.ingest()
        self.assertFalse(self.read(trading_day_verified=False)["candidates"])
        self.ingest()
        self.assertFalse(self.read(now=self.now.replace(hour=14))["candidates"])
    def test_data_failure_not_zero_candidates(self):
        self.ingest(data_health_verified=False)
        self.assertEqual(self.read()["status"],"data_blocked")
        self.ingest({"status":"api_error","verified_signals":[]})
        self.assertEqual(self.read()["status"],"scan_unavailable")
    def test_only_verified_gates_and_no_sample(self):
        for bad in (dict(self.signal,sample=True),dict(self.signal,checks={})):
            self.ingest({"status":"completed","verified_signals":[bad]})
            self.assertEqual(self.read()["status"],"unverified_candidates")
    def test_direction_and_deduplication(self):
        self.ingest({"status":"completed","verified_signals":[self.signal,self.signal]})
        self.assertEqual(len(self.read(direction="long")["candidates"]),1)
        self.assertEqual(self.read(direction="short")["status"],"no_candidates")
        self.assertEqual(self.read(direction="unknown")["status"],"invalid_direction")
    def test_empty_completed_only_with_health(self):
        self.ingest({"status":"completed","verified_signals":[]})
        self.assertEqual(self.read()["status"],"no_candidates")
    def test_future_clock_and_stale_scan(self):
        self.ingest()
        self.assertEqual(self.read(now=self.now-timedelta(seconds=1))["status"],"scan_stale")
        self.ingest()
        self.assertEqual(self.read(now=self.now+timedelta(seconds=91))["status"],"scan_stale")

if __name__ == "__main__":
    unittest.main()

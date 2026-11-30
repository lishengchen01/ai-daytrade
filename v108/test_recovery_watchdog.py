import json
import tempfile
import unittest
from pathlib import Path
from datetime import datetime, timezone, timedelta
from v108 import recovery_watchdog as w


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.status = self.root / "status.json"
        self.saved = self.root / "state.json"
        self.now = datetime(2026, 12, 1, 0, tzinfo=timezone.utc)
        self.task = {"verified": True, "enabled": True, "state": "Ready"}
        self.calls = []

    def report(self, seconds=700):
        self.status.write_text(json.dumps({"version": w.VERSION,
            "checked_at": (self.now-timedelta(seconds=seconds)).isoformat()}))

    def query(self, root, run=False):
        self.calls.append(run)
        return dict(self.task, requested=run and self.task["state"]=="Ready")

    def check(self, recover=False, now=None, query=None):
        return w.check(self.root, recover=recover, query=query or self.query,
                       status_path=self.status, state_path=self.saved, now=now or self.now)

    def test_default_read_only(self):
        self.report()
        self.assertEqual(self.check()["health"], "recoverable_stopped")
        self.assertEqual(self.calls, [False])
        self.assertFalse(self.saved.exists())

    def test_running_never_restarted_even_stale(self):
        self.task["state"]="Running"
        self.report()
        self.assertEqual(self.check(True)["health"],"running_heartbeat_unverified")
        self.assertEqual(self.calls,[False])

    def test_recent_ready_grace(self):
        self.report(30)
        self.assertEqual(self.check(True)["health"],"ready_grace_period")
        self.assertEqual(self.calls,[False])

    def test_invalid_or_missing_status(self):
        self.assertEqual(self.check(True)["health"],"heartbeat_missing_or_invalid")
        self.status.write_text("bad json")
        self.assertEqual(self.check(True)["action"],"no_start")
        self.assertNotIn(True,self.calls)

    def test_future_timestamp(self):
        self.report(-1)
        self.assertEqual(self.check(True)["health"],"clock_invalid")
        self.assertNotIn(True,self.calls)

    def test_unverified_disabled_unknown(self):
        self.report()
        for task in ({"verified":False},{"verified":True,"enabled":False},
                     {"verified":True,"enabled":True,"state":"Queued"}):
            self.task=task
            self.assertEqual(self.check(True)["action"],"no_start")
        self.assertNotIn(True,self.calls)

    def test_attempt_persisted_before_start_and_cooldown(self):
        self.report()
        def q(root,run=False):
            if run:
                self.assertEqual(len(json.loads(self.saved.read_text())["attempts"]),1)
            return self.query(root,run)
        self.assertEqual(self.check(True,query=q)["action"],"start_requested")
        self.assertEqual(self.check(True)["action"],"cooldown")
        self.assertEqual(self.calls.count(True),1)

    def test_two_attempts_per_hour(self):
        self.report()
        self.check(True)
        self.check(True,now=self.now+timedelta(seconds=901))
        self.assertEqual(self.check(True,now=self.now+timedelta(seconds=1802))["action"],"cooldown")
        self.assertEqual(self.calls.count(True),2)

    def test_failed_start_consumes_attempt(self):
        self.report()
        def q(root,run=False):
            self.calls.append(run)
            return dict(self.task,requested=False)
        self.assertEqual(self.check(True,query=q)["action"],"start_not_confirmed")
        self.assertEqual(self.check(True)["action"],"cooldown")

    def test_corrupt_state_blocks_recovery(self):
        self.report()
        self.saved.write_text("bad")
        self.assertEqual(self.check(True)["action"],"recovery_state_invalid")
        self.assertNotIn(True,self.calls)

    def test_recovery_requires_heartbeat_and_is_deduplicated(self):
        self.report()
        self.assertEqual(self.check(True)["event"],"scanner_health_state_changed")
        self.assertIsNone(self.check(True)["event"])
        self.task["state"]="Running"
        self.assertEqual(self.check(True)["health"],"running_heartbeat_unverified")
        self.report(30)
        self.assertEqual(self.check(True)["event"],"scanner_heartbeat_recovered")
        self.assertIsNone(self.check(True)["event"])

    def test_timezone_naive_rejected(self):
        self.status.write_text(json.dumps({"version":w.VERSION,"checked_at":"2026-12-01T00:00:00"}))
        self.assertEqual(self.check()["health"],"heartbeat_missing_or_invalid")


if __name__=="__main__":
    unittest.main()

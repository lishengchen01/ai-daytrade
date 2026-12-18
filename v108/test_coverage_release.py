"""Deployment-gate integration tests: synthetic inputs, mocked delivery only."""
import json
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from v108 import shadow_loop as shadow
from v108.coverage_release import selected_slot
from v108.signal_bridge import prepare_private_push_payloads, REQUIRED_CHECKS
from v1071.audit_live import audit_once
from v1071.scanner import scan_real
from v109.test_scanner_coverage_candidate import AffordableMixin, FakeClient, NOW, DAY, DAILY


class CoverageReleaseTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.flag=Path(self.tmp.name)/"coverage.json"
        self.cfg={"schema":"coverage-v109-one-session","enabled":True,"trading_date":DAY}

    def write(self, **kw):
        self.flag.write_text(json.dumps(dict(self.cfg,**kw)),encoding="utf-8")

    def test_default_absent_or_invalid_is_original(self):
        self.assertIsNone(selected_slot(NOW,self.flag))
        for kw in ({"enabled":"true"},{"enabled":False},
                   {"schema":"other"},{"trading_date":"2026-11-30"},{"extra":True}):
            self.write(**kw)
            self.assertIsNone(selected_slot(NOW,self.flag))
        self.flag.write_text("bad json")
        self.assertIsNone(selected_slot(NOW,self.flag))
        self.flag.write_text(" "*1025)
        self.assertIsNone(selected_slot(NOW,self.flag))

    def test_single_day_optin_and_rollback(self):
        self.write()
        self.assertEqual(selected_slot(NOW,self.flag),10)
        self.assertIsNone(selected_slot(NOW+timedelta(days=1),self.flag))
        self.assertIsNone(selected_slot(NOW.replace(hour=13,minute=21),self.flag))
        self.flag.unlink()
        self.assertIsNone(selected_slot(NOW,self.flag))

    def test_off_session_never_audits_or_dispatches(self):
        with patch("v108.shadow_loop.dispatch_from_private_audit") as dispatch:
            result=shadow.scan_summary(None,now=NOW.replace(hour=14),
                      audit=lambda *a,**k:self.fail("off-session audit"),coverage_slot=0)
            self.assertEqual(result["status"],"outside_session")
            dispatch.assert_not_called()

    def test_original_path_does_not_pass_new_argument(self):
        def original(client, now):
            return {"status":"completed","signals":[],"requests":0}
        with patch("v108.shadow_loop.dispatch_from_private_audit",return_value={}):
            result=shadow.scan_summary(None,now=NOW,audit=original,clock_source=lambda:NOW)
        self.assertEqual(result["coverage_mode"],"original_5")

    def test_candidate_from_audit_through_original_bridge_no_real_send(self):
        class Mixed(AffordableMixin,FakeClient):
            @property
            def requests_made(self):
                return len(self.calls)
            def quote(self,s):
                q=super().quote(s)
                if s in {str(1000+i) for i in range(5)}:
                    q["avgPrice"]=107*self.price_factor
                return q
        c=Mixed()
        def offline_audit(client,now,**kw):
            return audit_once(client,now=now,daily=DAILY,**kw)
        def offline_scan(*args,**kw):
            return scan_real(*args,clock=lambda:NOW,**kw)
        def fake_dispatch(result,now):
            candidates=result["verified_signals"]
            self.assertEqual(len(candidates),1)
            self.assertEqual(set(candidates[0]["checks"]),REQUIRED_CHECKS)
            self.assertTrue(all(x is True for x in candidates[0]["checks"].values()))
            p=prepare_private_push_payloads(candidates,now=now)
            self.assertEqual(len(p),1)
            self.assertEqual(p[0]["issuedAt"],NOW.isoformat())
            self.assertEqual(p[0]["symbol"],"1005")
            return {"push_ready_count":len(p),"attempted_alerts":0,"notifications_sent":0}
        with patch("v1071.audit_live.scan_real",side_effect=offline_scan),patch(
                "v108.shadow_loop.dispatch_from_private_audit",side_effect=fake_dispatch) as send:
            out=shadow.scan_summary(c,now=NOW,audit=offline_audit,clock_source=lambda:NOW,coverage_slot=0)
            send.assert_called_once()
        self.assertEqual(out["coverage_mode"],"candidate_5_plus_2")
        self.assertEqual(out["qualified_count"],1)
        self.assertEqual(out["requests"],38)
        self.assertEqual(out["notifications_sent"],0)
        self.assertNotIn("1005",json.dumps(out))
        self.assertNotIn("LONG_CONDITIONS",json.dumps(out))


if __name__=="__main__":
    unittest.main()

import json
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch
from v108 import operational_health as h
from v1071.fugle import FugleClient, MarketDataError
from v1071.push_service import create_app, ORIGIN

class HealthTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.now = datetime(2026,11,30,10,0,tzinfo=h.TW)
        self.scan = dict(version="V1.08.2-shadow",checked_at=self.now.isoformat(),
                         status="completed",requests=3,fugle_http_success=3,
                         fugle_http_error=0,fugle_rate_limited=0)
        self.token, self.fp = "a"*64, "b"*64
    def save(self, name, payload):
        p=self.root/name
        p.parent.mkdir(parents=True,exist_ok=True)
        p.write_text(json.dumps(payload),encoding="utf-8")
    def snap(self, **changes):
        self.save("shadow-v108-status.json",dict(self.scan,**changes))
        return h.snapshot(self.root,self.now)
    def optin(self, **changes):
        self.save("operational-health-opt-in.json",dict(
            enabled=True,token=self.token,device_sha256=self.fp,**changes))
    def test_recent_http_only(self):
        s=self.snap()
        self.assertTrue(s["scanner"]["fresh"])
        self.assertEqual(s["fugle"]["state"],"http_success_only")
    def test_legacy_no_counters_unverified(self):
        self.assertEqual(self.snap(fugle_http_success=None)["fugle"]["state"],"unverified")
    def test_no_requests_not_attempted(self):
        self.assertEqual(self.snap(requests=0,fugle_http_success=0)["fugle"]["state"],"not_attempted")
    def test_rate_limit_and_partial_error(self):
        self.assertEqual(self.snap(fugle_http_success=2,fugle_http_error=1,
                          fugle_rate_limited=1)["fugle"]["state"],"rate_limited")
        self.assertEqual(self.snap(fugle_http_success=2,fugle_http_error=1)["fugle"]["state"],"partial_error")
    def test_stale_and_future(self):
        for offset, state in [(-661,"stale"),(1,"unknown")]:
            s=self.snap(checked_at=(self.now+timedelta(seconds=offset)).isoformat())
            self.assertEqual(s["scanner"]["state"],state)
            self.assertEqual(s["fugle"]["state"],"unverified")
            self.assertIsNone(s["fugle"]["http_success"])
    def test_outside_session_not_api_success(self):
        s=self.snap(status="outside_session")
        self.assertEqual(s["fugle"]["state"],"not_checked_outside_session")
        self.assertIsNone(s["fugle"]["http_success"])
    def test_collector_independent_and_no_secret_export(self):
        self.save("v109-research/collector_status.json",dict(collector_version="1.09.1",
                  checked_at=self.now.isoformat(),api_key="NEVER_EXPORT"))
        s=self.snap(symbol="NEVER_EXPORT",error_type="NEVER_EXPORT",gate_counts={"NEVER_EXPORT":1})
        self.assertEqual(s["collector"]["state"],"recent")
        self.assertNotIn("NEVER_EXPORT",json.dumps(s))
    def test_missing_and_malformed_fail_closed(self):
        self.assertEqual(h.snapshot(self.root,self.now)["scanner"]["state"],"unknown")
        self.assertEqual(self.snap(status=[])["scanner"]["state"],"unknown")
        self.assertEqual(self.snap(requests=True)["fugle"]["state"],"unverified")
    def test_auth_off_wrong_token_wrong_device_and_changed_subscription(self):
        yes=lambda *_:True
        self.assertFalse(h.authorized(self.root,self.token,self.fp,yes))
        self.optin()
        self.assertTrue(h.authorized(self.root,self.token,self.fp,yes))
        self.assertFalse(h.authorized(self.root,"c"*64,self.fp,yes))
        self.assertFalse(h.authorized(self.root,self.token,"c"*64,yes))
        self.assertFalse(h.authorized(self.root,self.token,self.fp,lambda *_:False))
    def test_route_requires_auth_and_keeps_existing_health(self):
        app=create_app(); client=app.test_client()
        headers={"Origin":ORIGIN,"Authorization":"Bearer "+self.token,"X-Health-Device":self.fp}
        self.assertEqual(client.get("/api/v1/health",headers={"Origin":ORIGIN}).status_code,200)
        self.assertEqual(client.get("/api/v1/operational-health",headers={"Origin":"https://other.example"}).status_code,403)
        with patch.object(h,"ROOT",self.root),patch("v108.local_dispatch.owner_device_matches",return_value=True):
            self.assertEqual(client.get("/api/v1/operational-health",headers=headers).status_code,401)
            self.optin()
            r=client.get("/api/v1/operational-health",headers=headers)
            self.assertEqual(r.status_code,200)
            self.assertEqual(r.headers["Cache-Control"],"no-store")
            self.assertEqual(r.json["schema"],"daytrade-operational-health-v1")
            self.assertNotIn(self.token,r.get_data(as_text=True))
    def test_http_instrumentation_preserves_return_and_exception(self):
        c=FugleClient(key="synthetic")
        with patch.object(c,"_http_request",side_effect=[{"ok":True},MarketDataError("Fugle API HTTP 429")]):
            self.assertEqual(c._http("synthetic"),{"ok":True})
            with self.assertRaises(MarketDataError):
                c._http("synthetic")
        self.assertEqual((c.health_success,c.health_error,c.health_rate_limited),(1,1,1))


    def diag(self, **changes):
        self.save("shadow-v108-status.json",dict(
            dict(self.scan,qualified_count=2,push_ready_count=2,attempted_alerts=2,
                 notifications_sent=2,push_mode="LOCAL_PRIVATE_ENABLED"),**changes))
        return h.local_signal_diagnosis(self.root,self.now)

    def test_local_chain_provider_acceptance_is_not_handset_delivery(self):
        d=self.diag()
        self.assertEqual(d["state"],"provider_accepted_not_handset_verified")
        self.assertEqual(d["handset_delivery"],"unverified")

    def test_local_chain_stale_outside_session_and_error(self):
        for changes, expected in [
            (dict(checked_at=(self.now-timedelta(seconds=661)).isoformat()),"scanner_unverified"),
            (dict(status="outside_session"),"outside_session"),
            (dict(status="blocked_or_error"),"scan_not_completed")]:
            self.assertEqual(self.diag(**changes)["state"],expected)

    def test_local_chain_no_requests_or_candidates(self):
        zeros=dict(qualified_count=0,push_ready_count=0,attempted_alerts=0,notifications_sent=0)
        self.assertEqual(self.diag(requests=0,**zeros)["state"],"no_market_requests")
        self.assertEqual(self.diag(**zeros)["state"],"no_reported_candidates")
        self.assertEqual(self.diag(push_ready_count=0,attempted_alerts=0,notifications_sent=0)["state"],"no_push_ready_candidates")

    def test_local_chain_push_gates(self):
        for mode,expected in [("SHADOW_DISABLED","private_push_not_enabled"),
                              (None,"private_push_unverified"),
                              ("LOCAL_PRIVATE_ENABLED","no_attempt_reason_unverified")]:
            self.assertEqual(self.diag(push_mode=mode,attempted_alerts=0,notifications_sent=0)["state"],expected)

    def test_local_chain_zero_partial_and_inconsistent_acceptance(self):
        self.assertEqual(self.diag(notifications_sent=0)["state"],"attempted_no_provider_acceptance")
        self.assertEqual(self.diag(notifications_sent=1)["state"],"partial_provider_acceptance")
        self.assertEqual(self.diag(notifications_sent=3)["state"],"aggregate_unverified")
        self.assertEqual(self.diag(attempted_alerts=True)["state"],"aggregate_unverified")

    def test_local_chain_no_sensitive_values(self):
        d=self.diag(symbol="SENSITIVE",api_key="SENSITIVE",endpoint="SENSITIVE")
        self.assertNotIn("SENSITIVE",json.dumps(d))


    def test_dispatch_reason_counts_legacy_and_valid(self):
        self.assertNotIn("push_diagnostics",self.diag())
        d=self.diag(attempted_alerts=0,notifications_sent=0,
                    push_expired_before_send=1,push_duplicate_reservation=1,
                    push_owner_check_interrupted=0,push_provider_no_acceptance=0)
        self.assertEqual(d["push_diagnostics"]["push_expired_before_send"],1)
        self.assertEqual(d["push_diagnostics"]["push_duplicate_reservation"],1)

    def test_dispatch_reason_counts_inconsistent_rejected(self):
        d=self.diag(push_expired_before_send=1,push_duplicate_reservation=0,
                    push_owner_check_interrupted=0,push_provider_no_acceptance=0)
        self.assertNotIn("push_diagnostics",d)

if __name__ == "__main__":
    unittest.main()

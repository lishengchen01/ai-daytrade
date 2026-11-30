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

if __name__ == "__main__":
    unittest.main()

"""Actual mTLS + WebAuthn assertion + synthetic snapshot lifecycle."""
import threading
import unittest
from datetime import datetime,timedelta
from cryptography.hazmat.primitives.asymmetric import ec
from v1071.strategy import TW
from v109.integration_lab import test_browser_auth_lab as fixtures
from v109.integration_lab.browser_auth_lab import make_browser_lab
from v109.integration_lab.selection_browser_lab import SelectionBrowserLab

class SelectionTests(unittest.TestCase):
    setUpClass=classmethod(fixtures.BrowserTests.setUpClass.__func__)
    stop=fixtures.BrowserTests.stop
    req=fixtures.BrowserTests.req
    client=fixtures.BrowserTests.client
    registration=fixtures.BrowserTests.registration
    assertion=fixtures.BrowserTests.assertion
    register=fixtures.BrowserTests.register
    challenge=fixtures.BrowserTests.challenge
    finish=fixtures.BrowserTests.finish
    denied=fixtures.BrowserTests.denied
    def setUp(self):
        self.m=100.;self.now=datetime(2026,12,2,9,15,tzinfo=TW)
        self.access=SelectionBrowserLab(self.pin,wall=lambda:self.now,clock=lambda:self.m)
        self.s=make_browser_lab(self.access,server_cert=self.root/"server.crt",
            server_key=self.root/"server.key",test_ca=self.root/"ca.crt")
        self.t=threading.Thread(target=self.s.serve_forever,kwargs={"poll_interval":.02},daemon=True)
        self.t.start();self.addCleanup(self.stop)
        self.origin="https://127.0.0.1:"+str(self.s.server_port)
        self.access.approve_fixture()
        self.key=ec.generate_private_key(ec.SECP256R1())
        self.cid=b"synthetic-credential-id";self.counter=0
        self.register()
    def read(self,d="all"):
        return self.finish(self.assertion(self.challenge(d)),d)
    def test_both_and_direction(self):
        self.assertEqual(self.access.seed_fixture("both"),"qualified_read_only")
        r=self.read();self.assertEqual(r["candidates"],["fixture_long","fixture_short"])
        self.assertEqual(r["remaining_ms"],80000)
        self.assertEqual(r["approved_lots"],0);self.assertFalse(r["order_allowed"])
        self.assertEqual(self.read("short")["candidates"],["fixture_short"])
    def test_expiry_not_renewed(self):
        self.access.seed_fixture("both")
        self.m+=80;self.now+=timedelta(seconds=80)
        r=self.read();self.assertEqual(r["status"],"scan_stale");self.assertFalse(r["candidates"])
    def test_empty_unavailable_health_distinct(self):
        for scene,status in (("empty","no_candidates"),("unavailable","scan_unavailable"),
                             ("data_blocked","data_blocked"),("outside","outside_or_unverified_session")):
            self.access.seed_fixture(scene)
            r=self.read();self.assertEqual(r["status"],status);self.assertFalse(r["candidates"])
    def test_wrong_device_and_revoke(self):
        self.access.seed_fixture("both")
        c=self.assertion(self.challenge())
        self.denied(lambda:self.finish(c,who="other"))
        self.access.revoke();self.denied(lambda:self.finish(c))
    def test_no_arbitrary_audit(self):
        with self.assertRaises(ValueError):self.access.seed_fixture({})
    def test_monotonic_deadline_limits_display_when_wall_pauses(self):
        self.access.seed_fixture("both")
        self.m+=70
        r=self.read()
        self.assertEqual(r["remaining_ms"],10000)
if __name__=="__main__":unittest.main()

import concurrent.futures
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from cryptography.hazmat.primitives import hashes,serialization
from cryptography.hazmat.primitives.asymmetric import ec
from v109.integration_lab import test_issuance_lab as fixtures
from v109.integration_lab.persistent_issuance_lab import (PREFIX,create_fixture_ledger,
    PersistentIssuanceLab,LedgerBrowserLab)
from v109.integration_lab.browser_auth_lab import Blocked

class PersistenceTests(unittest.TestCase):
    # Reuse fixture generators without inheriting/rerunning the prior tests.
    payload=fixtures.IssuanceTests.payload
    send=fixtures.IssuanceTests.send
    leaf=fixtures.IssuanceTests.leaf
    activate=fixtures.IssuanceTests.activate

    def gate(self):
        return PersistentIssuanceLab(self.path,secret=self.secret,webhook_id="fixture-hook",
            ca_peer_pin=self.pin,wall=lambda:self.now,mono=lambda:self.m)

    def setUp(self):
        tmp=tempfile.TemporaryDirectory(prefix=PREFIX)
        self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name).resolve()/"ledger.sqlite3"
        create_fixture_ledger(self.path)
        fixtures.IssuanceTests.setUp(self)

    def activated(self):
        self.assertTrue(self.send())
        cert=self.leaf();self.assertTrue(self.activate(cert))
        return cert.fingerprint(hashes.SHA256())

    def test_restart_denies_and_keeps_single_device_reservation(self):
        pin=self.activated()
        self.g.close()
        new=self.gate();self.addCleanup(new.close)
        self.assertFalse(new.read_allowed(pin))
        with self.assertRaises(RuntimeError):new.approve_fixture()
        new.revoke();new.approve_fixture()

    def test_other_process_revokes_active_browser_and_pending_challenge(self):
        pin=self.activated()
        browser=LedgerBrowserLab(pin,issuer=self.g)
        browser.origin="https://127.0.0.1:12345"
        browser.approve_fixture()
        browser.register_options(pin)
        # New OS process receives only synthetic configuration, never real secrets.
        code=("import sys; from v109.integration_lab.persistent_issuance_lab import PersistentIssuanceLab; "
              "g=PersistentIssuanceLab(sys.argv[1],secret=bytes.fromhex(sys.argv[2]),"
              "webhook_id='fixture-hook',ca_peer_pin=bytes.fromhex(sys.argv[3]));g.revoke();g.close()")
        child=subprocess.run([sys.executable,"-B","-c",code,str(self.path),self.secret.hex(),self.pin.hex()],
                             capture_output=True,timeout=20)
        self.assertEqual(child.returncode,0)
        self.assertFalse(self.g.read_allowed(pin))
        with self.assertRaises(Blocked):browser.register_finish(pin,{})
        self.assertFalse(browser.approved)
        self.assertIsNone(browser.pending)

    def test_request_and_key_replay_blocked_after_restart(self):
        payload=self.payload()
        self.assertTrue(self.send(payload))
        self.g.close()
        self.g=self.gate();self.addCleanup(self.g.close)
        self.g.revoke();self.g.approve_fixture()
        self.assertFalse(self.send(payload))
        self.g.revoke();self.g.approve_fixture()
        self.assertFalse(self.send(self.payload())) # same key, newly signed CSR
        self.g.revoke();self.g.approve_fixture()
        self.key=ec.generate_private_key(ec.SECP256R1())
        self.assertTrue(self.send());self.assertTrue(self.activate(self.leaf()))

    def test_interrupted_pending_requires_explicit_revoke(self):
        self.assertTrue(self.send())
        self.g.close()
        new=self.gate();self.addCleanup(new.close)
        self.assertFalse(new.activate_fixture(self.leaf().public_bytes(
            serialization.Encoding.DER),verified_ca_cert=self.ca_cert))
        with self.assertRaises(RuntimeError):new.approve_fixture()
        new.revoke();new.approve_fixture()

    def test_concurrent_approval_only_one(self):
        self.g.revoke()
        peers=[self.gate() for _ in range(8)]
        for p in peers:self.addCleanup(p.close)
        def attempt(p):
            try:p.approve_fixture();return True
            except RuntimeError:return False
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
            self.assertEqual(sum(ex.map(attempt,peers)),1)

    def test_missing_or_corrupt_store_fails_closed(self):
        pin=self.activated()
        self.path.unlink()
        self.assertFalse(self.g.read_allowed(pin))
        with self.assertRaises(Exception):self.gate()
        self.path.write_bytes(b"not a database")
        self.assertFalse(self.g.read_allowed(pin))
        with self.assertRaises(Exception):self.gate()

    def test_external_revoke_blocks_late_activation(self):
        self.assertTrue(self.send())
        new=self.gate();self.addCleanup(new.close);new.revoke()
        self.assertFalse(self.activate(self.leaf()))

if __name__=="__main__":unittest.main()

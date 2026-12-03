"""Same issued fixture leaf participates in actual TLS and WebAuthn selection."""
import hashlib
import hmac
import ipaddress
import json
import secrets
import subprocess
import sys
import tempfile
import threading
import unittest
from datetime import datetime,timedelta,timezone
from pathlib import Path
from cryptography import x509
from cryptography.hazmat.primitives import hashes,serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID
from v1071.strategy import TW
from v109.integration_lab import test_browser_auth_lab as browser
from v109.integration_lab import test_issuance_lab as issuance
from v109.integration_lab.test_wire_issuance_lab import WireTests
from v109.integration_lab.browser_auth_lab import Blocked,make_browser_lab
from v109.integration_lab.persistent_issuance_lab import PREFIX,create_fixture_ledger
from v109.integration_lab.wire_issuance_lab import WireIssuanceLab
from v109.integration_lab.issued_selection_lab import IssuedSelectionLab

class IssuedSelectionTests(unittest.TestCase):
    payload=issuance.IssuanceTests.payload
    leaf=issuance.IssuanceTests.leaf
    activate=issuance.IssuanceTests.activate
    wire_csr=WireTests.wire_csr
    wire_final=WireTests.wire_final
    stop=browser.BrowserTests.stop
    req=browser.BrowserTests.req
    client=browser.BrowserTests.client
    registration=browser.BrowserTests.registration
    assertion=browser.BrowserTests.assertion
    register=browser.BrowserTests.register
    challenge=browser.BrowserTests.challenge
    finish=browser.BrowserTests.finish
    denied=browser.BrowserTests.denied

    def setUp(self):
        tmp=tempfile.TemporaryDirectory(prefix=PREFIX);self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name).resolve();self.path=self.root/"ledger.sqlite3"
        create_fixture_ledger(self.path)
        self.now=datetime.now(timezone.utc).replace(microsecond=0)-timedelta(seconds=2)
        self.session=datetime(2026,12,2,9,15,tzinfo=TW);self.m=100.
        self.secret=secrets.token_bytes(32);self.final_secret=secrets.token_bytes(32)
        self.tls_pin=secrets.token_bytes(32)
        self.ca=ec.generate_private_key(ec.SECP256R1())
        self.ca_cert=(x509.CertificateBuilder().subject_name(issuance.name("fixture-ca"))
            .issuer_name(issuance.name("fixture-ca")).public_key(self.ca.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(self.now-timedelta(minutes=1))
            .not_valid_after(self.now+timedelta(days=1))
            .add_extension(x509.BasicConstraints(ca=True,path_length=0),True)
            .sign(self.ca,hashes.SHA256()))
        self.pin=self.ca_cert.fingerprint(hashes.SHA256())
        self.key=ec.generate_private_key(ec.SECP256R1())
        self.g=WireIssuanceLab(self.path,secret=self.secret,webhook_id="fixture-hook",
            ca_peer_pin=self.pin,final_secret=self.final_secret,final_id="final-hook",
            tls_peer_pin=self.tls_pin,wall=lambda:self.now,mono=lambda:self.m)
        self.addCleanup(self.g.close)
        self.g.approve_fixture()
        self.cert=self.leaf()
        self.leaf_pin=self.cert.fingerprint(hashes.SHA256())
        (self.root/"ca.crt").write_bytes(self.ca_cert.public_bytes(serialization.Encoding.PEM))
        self.write_pair("owner",self.cert,self.key)
        other=ec.generate_private_key(ec.SECP256R1())
        self.write_pair("other",self.leaf(key=other,cn="other-fixture"),other)
        server=ec.generate_private_key(ec.SECP256R1())
        sc=(x509.CertificateBuilder().subject_name(issuance.name("fixture-server"))
            .issuer_name(self.ca_cert.subject).public_key(server.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(self.now-timedelta(minutes=1))
            .not_valid_after(self.now+timedelta(hours=1))
            .add_extension(x509.BasicConstraints(ca=False,path_length=None),True)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]),False)
            .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]),False)
            .sign(self.ca,hashes.SHA256()))
        self.write_pair("server",sc,server)
        self.access=IssuedSelectionLab(self.leaf_pin,issuer=self.g,
            wall=lambda:self.session,clock=lambda:self.m)
        self.s=make_browser_lab(self.access,server_cert=self.root/"server.crt",
            server_key=self.root/"server.key",test_ca=self.root/"ca.crt")
        self.t=threading.Thread(target=self.s.serve_forever,kwargs={"poll_interval":.02},daemon=True)
        self.t.start();self.addCleanup(self.stop)
        self.origin="https://127.0.0.1:"+str(self.s.server_port)

    def write_pair(self,n,c,k):
        (self.root/(n+".crt")).write_bytes(c.public_bytes(serialization.Encoding.PEM))
        (self.root/(n+".key")).write_bytes(k.private_bytes(serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))

    def hook(self,final=False):
        raw=json.dumps(self.wire_final() if final else self.wire_csr()).encode()
        fn=self.g.final_authorize if final else self.g.enrich
        return fn(raw,signature=hmac.digest(self.final_secret if final else self.secret,raw,"sha256").hex(),
            hook="final-hook" if final else "fixture-hook",peer=self.tls_pin)["allow"]

    def enroll(self):
        self.assertTrue(self.hook());self.assertTrue(self.hook(True))
        self.assertTrue(self.activate(self.cert))
        self.access.approve_fixture()
        self.key=ec.generate_private_key(ec.SECP256R1()) # independent WebAuthn key
        self.cid=b"fixture-browser-credential";self.counter=0
        self.register()

    def test_final_issued_leaf_required_before_browser_enrollment(self):
        with self.assertRaises(Blocked):self.access.approve_fixture()
        self.assertTrue(self.hook())
        with self.assertRaises(Blocked):self.access.approve_fixture()
        self.assertTrue(self.hook(True))
        with self.assertRaises(Blocked):self.access.approve_fixture()
        self.assertTrue(self.activate(self.cert));self.access.approve_fixture()
        self.denied(lambda:self.req("/register/options",{},"other"))

    def test_same_issued_leaf_and_webauthn_read(self):
        self.enroll();self.assertEqual(self.access.seed_fixture("both"),"qualified_read_only")
        ch=self.challenge("short");c=self.assertion(ch)
        self.denied(lambda:self.finish(c,"short",who="other"))
        r=self.finish(c,"short");self.assertEqual(r["candidates"],["fixture_short"])
        self.assertEqual(r["remaining_ms"],80000)
        self.assertFalse(r["order_allowed"]);self.assertEqual(r["approved_lots"],0)

    def test_independent_process_revocation_clears_selection(self):
        self.enroll();self.access.seed_fixture("both")
        c=self.assertion(self.challenge())
        child=subprocess.run([sys.executable,"-B","-c",
          "import sys; from v109.integration_lab.persistent_issuance_lab import PersistentIssuanceLab; g=PersistentIssuanceLab(sys.argv[1],secret=bytes.fromhex(sys.argv[2]),webhook_id='fixture-hook',ca_peer_pin=bytes.fromhex(sys.argv[3]));g.revoke();g.close()",
          str(self.path),self.secret.hex(),self.pin.hex()],capture_output=True,timeout=20)
        self.assertEqual(child.returncode,0)
        self.denied(lambda:self.finish(c))
        self.assertFalse(self.access.approved);self.assertIsNone(self.access.pending)
        self.assertEqual(self.access._gate._buffer._signals,())
        with self.assertRaises(Blocked):self.access.seed_fixture("both")

    def test_issued_leaf_expiry_blocks_read_and_registration(self):
        self.enroll();self.access.seed_fixture("both")
        c=self.assertion(self.challenge())
        self.now+=timedelta(hours=1)
        self.denied(lambda:self.finish(c))
        self.assertEqual(self.access._gate._buffer._signals,())
        with self.assertRaises(Blocked):self.access.approve_fixture()

if __name__=="__main__":unittest.main()

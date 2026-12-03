"""Synthetic signed CA webhook requests via real loopback mTLS."""
import hashlib
import hmac
import json
import secrets
import ssl
import tempfile
import threading
import unittest
from datetime import timedelta
from pathlib import Path
from urllib.request import Request,urlopen
from urllib.error import URLError
from cryptography.hazmat.primitives import hashes
from v109.integration_lab import test_issuance_lab as fixtures
from v109.integration_lab.test_tls_lab import certs
from v109.integration_lab.persistent_issuance_lab import PREFIX,create_fixture_ledger
from v109.integration_lab.wire_issuance_lab import WireIssuanceLab,make_wire_lab,CSR_FIELDS,CERT_FIELDS

class WireTests(unittest.TestCase):
    payload=fixtures.IssuanceTests.payload
    leaf=fixtures.IssuanceTests.leaf
    activate=fixtures.IssuanceTests.activate
    @classmethod
    def setUpClass(cls):
        cls.tls_tmp=tempfile.TemporaryDirectory(prefix="wire-tls-");cls.addClassCleanup(cls.tls_tmp.cleanup)
        cls.root=Path(cls.tls_tmp.name);certs(cls.root)
        cls.tls_pin=hashlib.sha256(ssl.PEM_cert_to_DER_cert((cls.root/"owner.crt").read_text())).digest()
    def gate(self):
        return WireIssuanceLab(self.path,secret=self.secret,webhook_id="fixture-hook",ca_peer_pin=self.pin,
            final_secret=self.final_secret,final_id="final-hook",tls_peer_pin=self.tls_pin,
            wall=lambda:self.now,mono=lambda:self.m)
    def setUp(self):
        self.final_secret=secrets.token_bytes(32)
        tmp=tempfile.TemporaryDirectory(prefix=PREFIX);self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name).resolve()/"ledger.sqlite3";create_fixture_ledger(self.path)
        fixtures.IssuanceTests.setUp(self)
        self.s=make_wire_lab(self.g,server_cert=self.root/"server.crt",server_key=self.root/"server.key",test_ca=self.root/"ca.crt")
        self.t=threading.Thread(target=self.s.serve_forever,kwargs={"poll_interval":.02},daemon=True)
        self.t.start();self.addCleanup(self.stop)
        self.url="https://127.0.0.1:"+str(self.s.server_port)
    def stop(self):
        self.s.shutdown();self.s.server_close();self.t.join(3)
    def wire_csr(self):
        d=self.payload();x={k:None for k in CSR_FIELDS}
        x.update(d["x509CertificateRequest"]);x.update(subject={"commonName":"fixture-owner-device"},version=0)
        d["x509CertificateRequest"]=x;return d
    def wire_final(self):
        d=self.payload();csr=d.pop("x509CertificateRequest")
        x={k:None for k in CERT_FIELDS}
        x.update(subject={"commonName":"fixture-owner-device"},issuer={},version=0,publicKey=csr["publicKey"],
                 publicKeyAlgorithm="ECDSA",keyUsage=["digitalSignature"],extKeyUsage=["clientAuth"],
                 basicConstraints={"isCA":False,"maxPathLen":-1},notBefore=d["timestamp"],
                 notAfter=(self.now+timedelta(minutes=30)).isoformat().replace("+00:00","Z"))
        d["x509Certificate"]=x;return d
    def req(self,path,d,who="owner",wrong_hook=False,wrong_sig=False):
        final=path=="/authorize";secret=self.final_secret if final else self.secret
        raw=json.dumps(d).encode()
        ctx=ssl.create_default_context(cafile=str(self.root/"ca.crt"))
        if who:ctx.load_cert_chain(self.root/(who+".crt"),self.root/(who+".key"))
        h={"X-Smallstep-Signature":"0"*64 if wrong_sig else hmac.digest(secret,raw,"sha256").hex(),
           "X-Smallstep-Webhook-ID":("fixture-hook" if wrong_hook or not final else "final-hook")}
        with urlopen(Request(self.url+path,data=raw,headers=h),context=ctx,timeout=5) as r:
            self.assertEqual(r.headers["Cache-Control"],"no-store")
            return json.load(r)["allow"]
    def test_enrich_then_final_then_signed_leaf(self):
        self.assertTrue(self.req("/enrich",self.wire_csr()))
        self.assertFalse(self.activate(self.leaf()))
        self.assertTrue(self.req("/authorize",self.wire_final()))
        self.assertFalse(self.activate(self.leaf(hours=.25)))
        cert=self.leaf();self.assertTrue(self.activate(cert))
        self.assertTrue(self.g.read_allowed(cert.fingerprint(hashes.SHA256())))
        self.g.revoke();self.assertFalse(self.g.read_allowed(cert.fingerprint(hashes.SHA256())))
    def test_other_tls_peer_and_bad_signature(self):
        self.assertFalse(self.req("/enrich",self.wire_csr(),who="other"))
        self.assertFalse(self.req("/enrich",self.wire_csr(),wrong_sig=True))
        self.assertTrue(self.req("/enrich",self.wire_csr()))
    def test_wrong_hook_or_final_before_enrich_denies(self):
        self.assertFalse(self.req("/authorize",self.wire_final()))
        self.assertFalse(self.activate(self.leaf()))
    def test_final_key_use_escalation_denies(self):
        self.assertTrue(self.req("/enrich",self.wire_csr()))
        d=self.wire_final();d["x509Certificate"]["extKeyUsage"].append("serverAuth")
        self.assertFalse(self.req("/authorize",d));self.assertFalse(self.activate(self.leaf()))
    def test_final_wrong_hook_denies(self):
        self.assertTrue(self.req("/enrich",self.wire_csr()))
        self.assertFalse(self.req("/authorize",self.wire_final(),wrong_hook=True))
        self.assertFalse(self.activate(self.leaf()))
    def test_revocation_between_hooks(self):
        self.assertTrue(self.req("/enrich",self.wire_csr()));self.g.revoke()
        self.assertFalse(self.req("/authorize",self.wire_final()))
        self.assertFalse(self.activate(self.leaf()))
    def test_final_replay_blocks_activation(self):
        self.assertTrue(self.req("/enrich",self.wire_csr()))
        d=self.wire_final();self.assertTrue(self.req("/authorize",d))
        self.assertFalse(self.req("/authorize",d));self.assertFalse(self.activate(self.leaf()))
if __name__=="__main__":unittest.main()

"""Real loopback TLS handshake, synthetic data and temporary certificates only."""
import hashlib
import json
import ssl
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.request import Request,urlopen
from urllib.error import HTTPError,URLError
from v109.integration_lab.test_retention_gate import NOW,audit
from v109.integration_lab.tls_lab import LabAccess,make_tls_lab

def certs(root):
    def run(*args):
        subprocess.run(["openssl",*args],cwd=root,check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=15)
    run("req","-x509","-newkey","rsa:2048","-nodes","-keyout","ca.key","-out","ca.crt","-days","1","-subj","/CN=Disposable Lab CA","-addext","basicConstraints=critical,CA:TRUE","-addext","keyUsage=critical,keyCertSign,cRLSign")
    for name,kind in (("server","serverAuth"),("owner","clientAuth"),("other","clientAuth")):
        run("req","-new","-newkey","rsa:2048","-nodes","-keyout",name+".key","-out",name+".csr","-subj","/CN=Disposable "+name)
        ext="basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature,keyEncipherment\nextendedKeyUsage="+kind+"\n"
        if name=="server": ext+="subjectAltName=IP:127.0.0.1\n"
        (root/(name+".ext")).write_text(ext)
        run("x509","-req","-in",name+".csr","-CA","ca.crt","-CAkey","ca.key","-CAcreateserial","-out",name+".crt","-days","1","-extfile",name+".ext")

class TLSLabTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory(prefix="daytrade-tls-lab-")
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.root=Path(cls.tmp.name)
        certs(cls.root)
        cls.fp=hashlib.sha256(ssl.PEM_cert_to_DER_cert((cls.root/"owner.crt").read_text())).hexdigest()
    def setUp(self):
        self.m=100.0
        self.a=LabAccess(self.fp,wall=lambda:NOW,monotonic=lambda:self.m)
        self.addCleanup(self.a.close)
        self.a.enable_fixture()
        self.assertEqual(self.a.accept_fixture_audit(dict(mode="synthetic-only",audit=audit()),day_verified=True,health_verified=True),"qualified_read_only")
        self.s=make_tls_lab(self.a,server_cert=self.root/"server.crt",server_key=self.root/"server.key",test_ca=self.root/"ca.crt")
        self.t=threading.Thread(target=self.s.serve_forever,kwargs={"poll_interval":.02},daemon=True);self.t.start()
        self.addCleanup(self.stop)
        self.url="https://127.0.0.1:"+str(self.s.server_port)
    def stop(self):
        self.s.shutdown();self.s.server_close();self.t.join(3)
    def ctx(self,name="owner",tls12=False):
        c=ssl.create_default_context(cafile=str(self.root/"ca.crt"))
        if name: c.load_cert_chain(self.root/(name+".crt"),self.root/(name+".key"))
        if tls12:c.maximum_version=ssl.TLSVersion.TLSv1_2
        return c
    def req(self,path,ctx=None,nonce=None,headers=None,method="GET"):
        h=dict(headers or {})
        if nonce is not None:h["X-Lab-Nonce"]=nonce
        with urlopen(Request(self.url+path,headers=h,method=method),context=ctx or self.ctx(),timeout=4) as r:
            self.assertEqual(r.headers["Cache-Control"],"no-store")
            return json.load(r)
    def challenge(self,d="all"):
        return self.req("/challenge?direction="+d)["nonce"]
    def read(self,n,d="all"):
        return self.req("/read?direction="+d,nonce=n)
    def denied(self,fn,code=403):
        with self.assertRaises(HTTPError) as e:fn()
        self.assertEqual(e.exception.code,code)
    def test_real_mtls_candidate_metadata(self):
        x=self.read(self.challenge())
        self.assertEqual(x["mode"],"synthetic-only")
        self.assertEqual(x["status"],"qualified_read_only")
        self.assertEqual(x["approved_lots"],0);self.assertFalse(x["order_allowed"])
        self.assertEqual(set(x["candidates"][0]),{"symbol","direction","signalId","issuedAt","expiresAt","approved_lots","order_allowed"})
    def test_no_certificate(self):
        with self.assertRaises((URLError,ssl.SSLError,ConnectionError)):
            self.req("/challenge?direction=all",ctx=self.ctx(None))
    def test_same_ca_different_device(self):
        self.denied(lambda:self.req("/challenge?direction=all",ctx=self.ctx("other")))
    def test_tls12_blocked(self):
        with self.assertRaises((URLError,ssl.SSLError,ConnectionError)):
            self.req("/challenge?direction=all",ctx=self.ctx(tls12=True))
    def test_replay(self):
        n=self.challenge();self.read(n);self.denied(lambda:self.read(n))
    def test_wrong_direction_consumed(self):
        n=self.challenge("long");self.denied(lambda:self.read(n,"short"));self.denied(lambda:self.read(n,"long"))
    def test_new_challenge_invalidates_old(self):
        old=self.challenge();new=self.challenge()
        self.denied(lambda:self.read(old));self.assertEqual(self.read(new)["status"],"qualified_read_only")
    def test_expired_challenge(self):
        n=self.challenge();self.m+=10;self.denied(lambda:self.read(n))
    def test_revocation(self):
        n=self.challenge();self.a.revoke()
        self.denied(lambda:self.read(n));self.denied(self.challenge)
        self.a.enable_fixture();self.denied(lambda:self.read(n))
        self.assertEqual(self.read(self.challenge())["status"],"not_connected")
    def test_expired_audit_not_renewed_by_challenge(self):
        self.m+=80
        self.assertEqual(self.read(self.challenge())["status"],"scan_stale")
    def test_synthetic_source_only(self):
        self.assertEqual(self.a.accept_fixture_audit({"audit":audit()},day_verified=True,health_verified=True),"authorization_blocked")
        self.denied(self.challenge)
    def test_health_failure_no_candidate(self):
        self.assertEqual(self.a.accept_fixture_audit(dict(mode="synthetic-only",audit=audit()),day_verified=True,health_verified=False),"data_blocked")
        x=self.read(self.challenge())
        self.assertEqual(x["status"],"data_blocked");self.assertEqual(x["candidates"],[])
    def test_invalid_request(self):
        self.denied(lambda:self.req("/challenge?direction=all&owner_verified=true"),400)
        self.denied(lambda:self.req("/challenge?direction=all",headers={"Origin":"https://example.invalid"}))
        self.denied(lambda:self.req("/challenge?direction=all",headers={"Host":"example.invalid"}))
    def test_no_write_endpoint(self):
        self.denied(lambda:self.req("/read?direction=all",method="POST"),405)
if __name__=="__main__":unittest.main()

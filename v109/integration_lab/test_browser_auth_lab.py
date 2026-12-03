"""Real test signatures and mTLS; no real owner data or Apple attestation."""
import base64
import hashlib
import json
import ssl
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.request import Request,urlopen
from urllib.error import HTTPError,URLError
import cbor2
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from v109.integration_lab.test_tls_lab import certs
from v109.integration_lab.browser_auth_lab import BrowserLab,make_browser_lab

def b64(b): return base64.urlsafe_b64encode(b).rstrip(b"=").decode()
def sha(b): return hashlib.sha256(b).digest()

class BrowserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory(prefix="browser-auth-lab-")
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.root=Path(cls.tmp.name); certs(cls.root)
        cls.pin=sha(ssl.PEM_cert_to_DER_cert((cls.root/"owner.crt").read_text()))
    def setUp(self):
        self.m=100.
        self.access=BrowserLab(self.pin,clock=lambda:self.m)
        self.s=make_browser_lab(self.access,server_cert=self.root/"server.crt",
            server_key=self.root/"server.key",test_ca=self.root/"ca.crt")
        self.t=threading.Thread(target=self.s.serve_forever,kwargs={"poll_interval":.02},daemon=True)
        self.t.start(); self.addCleanup(self.stop)
        self.origin="https://127.0.0.1:"+str(self.s.server_port)
        self.access.approve_fixture()
        self.key=ec.generate_private_key(ec.SECP256R1())
        self.cid=b"synthetic-credential-id"; self.counter=0
    def stop(self):
        self.access.revoke(); self.s.shutdown(); self.s.server_close(); self.t.join(3)
    def req(self,path,body,who="owner",origin=None):
        ctx=ssl.create_default_context(cafile=str(self.root/"ca.crt"))
        if who: ctx.load_cert_chain(self.root/(who+".crt"),self.root/(who+".key"))
        h={"Origin":self.origin if origin is None else origin,
           "Sec-Fetch-Site":"same-origin","Content-Type":"application/json"}
        with urlopen(Request(self.origin+path,data=json.dumps(body).encode(),headers=h),
                     context=ctx,timeout=5) as r:
            self.assertEqual(r.headers["Cache-Control"],"no-store, private")
            return json.load(r)
    def client(self,kind,challenge,origin=None,cross=False):
        return json.dumps({"type":"webauthn."+kind,"challenge":challenge,
            "origin":self.origin if origin is None else origin,"crossOrigin":cross},
            separators=(",",":")).encode()
    def registration(self,ch,flags=0x45):
        num=self.key.public_key().public_numbers()
        cose={1:2,3:-7,-1:1,-2:num.x.to_bytes(32,"big"),-3:num.y.to_bytes(32,"big")}
        auth=sha(b"127.0.0.1")+bytes([flags])+b"\0"*4+b"\0"*16+len(self.cid).to_bytes(2,"big")+self.cid+cbor2.dumps(cose)
        att=cbor2.dumps({"fmt":"none","attStmt":{},"authData":auth})
        return {"id":b64(self.cid),"rawId":b64(self.cid),"type":"public-key",
                "response":{"clientDataJSON":b64(self.client("create",ch)),"attestationObject":b64(att)}}
    def assertion(self,ch,flags=5,origin=None,cross=False,other_key=False):
        self.counter+=1
        client=self.client("get",ch,origin,cross)
        auth=sha(b"127.0.0.1")+bytes([flags])+self.counter.to_bytes(4,"big")
        k=ec.generate_private_key(ec.SECP256R1()) if other_key else self.key
        sig=k.sign(auth+sha(client),ec.ECDSA(hashes.SHA256()))
        return {"id":b64(self.cid),"rawId":b64(self.cid),"type":"public-key",
                "response":{"clientDataJSON":b64(client),"authenticatorData":b64(auth),"signature":b64(sig)}}
    def register(self,flags=0x45):
        ch=self.req("/register/options",{})["challenge"]
        return self.req("/register/finish",{"credential":self.registration(ch,flags)})
    def challenge(self,d="all"):
        return self.req("/read/options",{"direction":d})["challenge"]
    def finish(self,c,d="all",who="owner"):
        return self.req("/read/finish",{"direction":d,"credential":c},who)
    def denied(self,fn):
        with self.assertRaises(HTTPError) as e: fn()
        self.assertEqual(e.exception.code,403)
    def test_real_mtls_registration_and_signature(self):
        self.assertEqual(self.register()["status"],"fixture_registered")
        result=self.finish(self.assertion(self.challenge()))
        self.assertEqual(result,{"mode":"synthetic-only","status":"not_connected",
            "candidates":[],"approved_lots":0,"order_allowed":False})
    def test_other_certificate_and_no_certificate(self):
        self.denied(lambda:self.req("/register/options",{},"other"))
        with self.assertRaises((URLError,ssl.SSLError,ConnectionError)):
            self.req("/register/options",{},None)
    def test_no_uv_registration(self):
        self.denied(lambda:self.register(0x41))
    def test_replay_and_wrong_key(self):
        self.register()
        c=self.assertion(self.challenge()); self.finish(c)
        self.denied(lambda:self.finish(c))
        self.denied(lambda:self.finish(self.assertion(self.challenge(),other_key=True)))
    def test_direction_and_expiry(self):
        self.register()
        c=self.assertion(self.challenge("long"))
        self.denied(lambda:self.finish(c,"short")); self.denied(lambda:self.finish(c,"long"))
        c=self.assertion(self.challenge()); self.m+=60
        self.denied(lambda:self.finish(c))
    def test_revocation_and_no_replacement(self):
        self.register(); self.denied(lambda:self.req("/register/options",{}))
        c=self.assertion(self.challenge()); self.access.revoke()
        self.denied(lambda:self.finish(c))
    def test_origin_uv_and_cross_origin(self):
        self.denied(lambda:self.req("/register/options",{},origin="https://wrong.invalid"))
        self.register()
        for kwargs in ({"flags":1},{"origin":"https://wrong.invalid"},{"cross":True}):
            self.denied(lambda:self.finish(self.assertion(self.challenge(),**kwargs)))
    def test_backup_eligible_is_not_transport_identity(self):
        self.register(flags=0x4d)
        c=self.assertion(self.challenge(),flags=0x0d)
        self.denied(lambda:self.finish(c,who="other"))
        self.assertEqual(self.finish(c)["status"],"not_connected")
        self.denied(lambda:self.finish(self.assertion(self.challenge(),flags=5)))
    def get_ui(self,path,who="owner",headers=None):
        ctx=ssl.create_default_context(cafile=str(self.root/"ca.crt"))
        if who: ctx.load_cert_chain(self.root/(who+".crt"),self.root/(who+".key"))
        return urlopen(Request(self.origin+path,headers=headers or {}),context=ctx,timeout=5)
    def test_ui_assets_require_owner_and_no_store(self):
        for path,fragment,mime in (("/",b'id="register"',"text/html"),
             ("/browser-lab.mjs",b"navigator.credentials","text/javascript"),
             ("/browser-lab.css",b"color-scheme","text/css")):
            with self.get_ui(path) as r:
                self.assertIn(fragment,r.read())
                self.assertIn(mime,r.headers["Content-Type"])
                self.assertEqual(r.headers["Cache-Control"],"no-store, private")
                self.assertIn("frame-ancestors 'none'",r.headers["Content-Security-Policy"])
            self.denied(lambda:self.get_ui(path,"other"))
        self.access.revoke()
        self.denied(lambda:self.get_ui("/"))
    def test_ui_rejects_cross_site_and_non_asset(self):
        self.denied(lambda:self.get_ui("/",headers={"Sec-Fetch-Site":"cross-site"}))
        self.denied(lambda:self.get_ui("/",headers={"Host":"wrong.invalid"}))
        for path in ("/register/options","/read/finish","/browser-lab.mjs?x=1","/browser_auth_lab.py"):
            with self.assertRaises(HTTPError) as e: self.get_ui(path)
            self.assertEqual(e.exception.code,405)
if __name__=="__main__": unittest.main()

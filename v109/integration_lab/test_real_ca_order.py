"""Actual upstream step-ca daemon, isolated negative ACME test.

No Apple hardware, real device identifier, public listener or production CA.
No device-attest challenge is manufactured or accepted. Only prove that a real
ACME order cannot finalize before attestation, using disposable CA/account keys.
"""
import base64
import json
import os
import socket
import ssl
import subprocess
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, build_opener, HTTPSHandler, HTTPRedirectHandler, ProxyHandler
from cryptography import x509
from cryptography.hazmat.primitives import hashes,serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.x509.oid import NameOID

def b64(b): return base64.urlsafe_b64encode(b).rstrip(b"=").decode("ascii")
def compact(obj): return json.dumps(obj,separators=(",",":")).encode("utf-8")
def name(s): return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,s)])

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*a,**kw): return None

class RealCAOrderTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(prefix="daytrade-actual-ca-")
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        now=datetime.now(timezone.utc)
        rk=ec.generate_private_key(ec.SECP256R1());ik=ec.generate_private_key(ec.SECP256R1())
        def ca_cert(subject,key,issuer,signer,limit):
            return (x509.CertificateBuilder().subject_name(subject).issuer_name(issuer)
                .public_key(key.public_key()).serial_number(x509.random_serial_number())
                .not_valid_before(now-timedelta(minutes=5)).not_valid_after(now+timedelta(days=1))
                .add_extension(x509.BasicConstraints(ca=True,path_length=limit),critical=True)
                .add_extension(x509.KeyUsage(False,False,False,False,False,True,True,False,False),critical=True)
                .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()),critical=False)
                .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(signer.public_key()),critical=False)
                .sign(signer,hashes.SHA256()))
        root_cert=ca_cert(name("isolated test root"),rk,name("isolated test root"),rk,1)
        inter=ca_cert(name("isolated test intermediate"),ik,root_cert.subject,rk,0)
        (self.root/"root.crt").write_bytes(root_cert.public_bytes(serialization.Encoding.PEM))
        (self.root/"inter.crt").write_bytes(inter.public_bytes(serialization.Encoding.PEM))
        (self.root/"inter.key").write_bytes(ik.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))
        (self.root/"inter.key").chmod(0o600)
        with socket.socket() as s:
            s.bind(("127.0.0.1",0));port=s.getsockname()[1]
        self.origin="https://127.0.0.1:"+str(port)
        cfg={"root":str(self.root/"root.crt"),"crt":str(self.root/"inter.crt"),
             "key":str(self.root/"inter.key"),"address":"127.0.0.1:"+str(port),
             "dnsNames":["127.0.0.1"],"db":{"type":"badgerv2","dataSource":str(self.root/"db")},
             "authority":{"enableAdmin":False,"provisioners":[
                {"type":"ACME","name":"synthetic-apple-only","challenges":["device-attest-01"],
                 "attestationFormats":["apple"],"claims":{"disableRenewal":True,"disableSmallstepExtensions":True}}
             ]}}
        conf=self.root/"ca.json";conf.write_bytes(compact(cfg))
        log=open(self.root/"ca.log","wb")
        self.addCleanup(log.close)
        env={**os.environ,"STEPPATH":str(self.root/"step"),"HOME":str(self.root)}
        proc=subprocess.Popen([os.environ["DAYTRADE_STEP_CA"],str(conf)],cwd=self.root,
            env=env,stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT)
        def stop():
            if proc.poll() is None:
                proc.terminate()
                try:proc.wait(timeout=10)
                except subprocess.TimeoutExpired:proc.kill();proc.wait(timeout=5)
        self.addCleanup(stop)
        self.opener=build_opener(ProxyHandler({}),HTTPSHandler(context=ssl.create_default_context(cafile=str(self.root/"root.crt"))),NoRedirect())
        self.directory=None
        for _ in range(100):
            if proc.poll() is not None:break
            try:
                code,_,body=self.http(self.origin+"/acme/synthetic-apple-only/directory")
                if code==200:
                    self.directory=json.loads(body);break
            except (URLError,TimeoutError,ConnectionError):pass
            time.sleep(.2)
        if self.directory is None:
            log.flush()
            # Ephemeral test CA only; print the error class, not its raw logs.
            self.fail("actual step-ca did not expose its TLS directory; process status="+str(proc.poll()))
        self.acct=ec.generate_private_key(ec.SECP256R1())
        p=self.acct.public_key().public_numbers()
        self.jwk={"kty":"EC","crv":"P-256","x":b64(p.x.to_bytes(32,"big")),"y":b64(p.y.to_bytes(32,"big"))}
        self.kid=None

    def http(self,url,method="GET",body=None,headers=None):
        u=urlsplit(url);origin=urlsplit(self.origin)
        if u.scheme!="https" or u.netloc!=origin.netloc or u.fragment or u.username or u.password:
            raise AssertionError("non-loopback CA URL")
        req=Request(url,data=body,headers=headers or {},method=method)
        try:
            with self.opener.open(req,timeout=5) as r:
                return r.status,r.headers,r.read(65536)
        except HTTPError as e:
            return e.code,e.headers,e.read(65536)

    def signed(self,url,payload,*,new=False):
        code,headers,_=self.http(self.directory["newNonce"],"HEAD")
        self.assertIn(code,(200,204))
        protected={"alg":"ES256","nonce":headers["Replay-Nonce"],"url":url}
        protected["jwk" if new else "kid"]=self.jwk if new else self.kid
        a=b64(compact(protected));b="" if payload is None else b64(compact(payload))
        r,s=decode_dss_signature(self.acct.sign((a+"."+b).encode(),ec.ECDSA(hashes.SHA256())))
        wire=compact({"protected":a,"payload":b,"signature":b64(r.to_bytes(32,"big")+s.to_bytes(32,"big"))})
        return self.http(url,"POST",wire,{"Content-Type":"application/jose+json"})

    def test_actual_ca_requires_hardware_attestation_before_issuance(self):
        code,h,body=self.signed(self.directory["newAccount"],{"termsOfServiceAgreed":True},new=True)
        self.assertIn(code,(200,201),"actual ACME account not created")
        self.kid=h["Location"];self.assertTrue(self.kid)
        code,h,body=self.signed(self.directory["newOrder"],{"identifiers":[{"type":"permanent-identifier","value":"fixture-owner-device"}]})
        self.assertEqual(code,201,"actual device order not created")
        order=json.loads(body);order_url=h["Location"]
        self.assertEqual(order["status"],"pending")
        self.assertEqual(len(order["authorizations"]),1)
        code,_,body=self.signed(order["authorizations"][0],None)
        self.assertEqual(code,200)
        auth=json.loads(body)
        self.assertEqual(auth["status"],"pending")
        self.assertEqual([c["type"] for c in auth["challenges"]],["device-attest-01"])
        key=ec.generate_private_key(ec.SECP256R1())
        csr=x509.CertificateSigningRequestBuilder().subject_name(name("fixture-owner-device")).sign(key,hashes.SHA256())
        code,_,body=self.signed(order["finalize"],{"csr":b64(csr.public_bytes(serialization.Encoding.DER))})
        self.assertIn(code,(400,403),"unattested device finalization must fail")
        self.assertTrue(json.loads(body).get("type","").endswith("orderNotReady"))
        code,_,body=self.signed(order_url,None)
        self.assertEqual(code,200)
        final=json.loads(body)
        self.assertEqual(final["status"],"pending")
        self.assertFalse(final.get("certificate"))
        print("ACTUAL STEP-CA TLS DIRECTORY / ACME ACCOUNT / DEVICE-ONLY CHALLENGE / UNATTESTED FINALIZATION BLOCKED")


    def invalid_attestation_order(self,payload):
        code,h,_=self.signed(self.directory["newAccount"],{"termsOfServiceAgreed":True},new=True)
        self.assertIn(code,(200,201))
        self.kid=h["Location"]
        code,h,body=self.signed(self.directory["newOrder"],{"identifiers":[{"type":"permanent-identifier","value":"fixture-owner-device"}]})
        self.assertEqual(code,201)
        order=json.loads(body);order_url=h["Location"]
        code,_,body=self.signed(order["authorizations"][0],None)
        self.assertEqual(code,200)
        auth=json.loads(body)
        self.assertEqual([c["type"] for c in auth["challenges"]],["device-attest-01"])
        challenge=auth["challenges"][0]
        code,_,body=self.signed(challenge["url"],payload)
        self.assertEqual(code,200)
        rejected=json.loads(body)
        self.assertEqual(rejected["status"],"invalid")
        self.assertTrue(rejected.get("error",{}).get("type","").endswith("badAttestationStatement"))
        code,_,body=self.signed(order["authorizations"][0],None)
        self.assertEqual(code,200)
        persisted=json.loads(body)
        # v0.30.2 Authorization.UpdateStatus leaves authz pending unless
        # a challenge becomes valid or the authorization expires.
        self.assertEqual(persisted["status"],"pending")
        self.assertEqual(len(persisted["challenges"]),1)
        self.assertEqual(persisted["challenges"][0]["status"],"invalid")
        self.assertTrue(persisted["challenges"][0].get("error",{}).get("type","").endswith("badAttestationStatement"))
        key=ec.generate_private_key(ec.SECP256R1())
        csr=x509.CertificateSigningRequestBuilder().subject_name(name("fixture-owner-device")).sign(key,hashes.SHA256())
        code,_,body=self.signed(order["finalize"],{"csr":b64(csr.public_bytes(serialization.Encoding.DER))})
        self.assertIn(code,(400,403))
        self.assertTrue(json.loads(body).get("type","").endswith("orderNotReady"))
        code,_,body=self.signed(order_url,None)
        self.assertEqual(code,200)
        final=json.loads(body)
        self.assertEqual(final["status"],"pending")
        self.assertFalse(final.get("certificate"))

    def test_empty_apple_attestation_is_rejected(self):
        self.invalid_attestation_order({"attObj":""})

    def test_non_apple_format_is_rejected(self):
        # Minimal CBOR map {"fmt":"tpm"}, deliberately incomplete, no attestation.
        self.invalid_attestation_order({"attObj":b64(b"\xa1\x63fmt\x63tpm")})

    def test_apple_claim_without_certificate_is_rejected(self):
        # Minimal CBOR map {"fmt":"apple","attStmt":{}}, no chain or hardware proof.
        self.invalid_attestation_order({"attObj":b64(b"\xa2\x63fmt\x65apple\x67attStmt\xa0")})

if __name__=="__main__":unittest.main()

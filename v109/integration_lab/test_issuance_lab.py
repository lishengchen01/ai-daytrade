import base64
import concurrent.futures
import hmac
import json
import secrets
import unittest
from datetime import datetime,timedelta,timezone
from cryptography import x509
from cryptography.hazmat.primitives import hashes,serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID,ExtendedKeyUsageOID
from v109.integration_lab.issuance_lab import IssuanceLab,DEVICE,PROVISIONER

def name(cn): return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,cn)])
def b64(b): return base64.b64encode(b).decode()
def spki(k): return k.public_bytes(serialization.Encoding.DER,serialization.PublicFormat.SubjectPublicKeyInfo)
class IssuanceTests(unittest.TestCase):
    def setUp(self):
        self.now=datetime(2026,12,1,12,tzinfo=timezone.utc); self.m=100.
        self.secret=secrets.token_bytes(32); self.ca=ec.generate_private_key(ec.SECP256R1())
        self.key=ec.generate_private_key(ec.SECP256R1())
        self.ca_cert=x509.CertificateBuilder().subject_name(name("fixture-ca")).issuer_name(name("fixture-ca")).public_key(self.ca.public_key()).serial_number(x509.random_serial_number()).not_valid_before(self.now-timedelta(minutes=1)).not_valid_after(self.now+timedelta(days=1)).add_extension(x509.BasicConstraints(ca=True,path_length=0),True).sign(self.ca,hashes.SHA256())
        self.pin=self.ca_cert.fingerprint(hashes.SHA256())
        self.g=self.gate();self.addCleanup(self.g.close)
        self.g.approve_fixture()
    def gate(self): return IssuanceLab(secret=self.secret,webhook_id="fixture-hook",ca_peer_pin=self.pin,wall=lambda:self.now,mono=lambda:self.m)
    def payload(self,**updates):
        csr=x509.CertificateSigningRequestBuilder().subject_name(name(DEVICE)).sign(self.key,hashes.SHA256())
        d={"timestamp":self.now.isoformat().replace("+00:00","Z"),"provisionerName":PROVISIONER,"attestationData":{"permanentIdentifier":DEVICE},"x509CertificateRequest":{"raw":b64(csr.public_bytes(serialization.Encoding.DER)),"publicKey":b64(spki(self.key.public_key())),"publicKeyAlgorithm":"ECDSA"}}
        d.update(updates)
        return d
    def send(self,d=None,raw=None,**kwargs):
        body=raw if raw is not None else json.dumps(self.payload() if d is None else d).encode()
        args={"signature":hmac.digest(self.secret,body,"sha256").hex(),"webhook_id":"fixture-hook","ca_peer_pin":self.pin}
        args.update(kwargs)
        return self.g.authorize_csr(body,**args)["allow"]
    def leaf(self,key=None,cn=DEVICE,hours=.5,eku=ExtendedKeyUsageOID.CLIENT_AUTH):
        key=key or self.key
        return x509.CertificateBuilder().subject_name(name(cn)).issuer_name(self.ca_cert.subject).public_key(key.public_key()).serial_number(x509.random_serial_number()).not_valid_before(self.now).not_valid_after(self.now+timedelta(hours=hours)).add_extension(x509.BasicConstraints(ca=False,path_length=None),True).add_extension(x509.ExtendedKeyUsage([eku]),False).add_extension(x509.KeyUsage(digital_signature=True,content_commitment=False,key_encipherment=False,data_encipherment=False,key_agreement=False,key_cert_sign=False,crl_sign=False,encipher_only=False,decipher_only=False),True).sign(self.ca,hashes.SHA256())
    def activate(self,cert): return self.g.activate_fixture(cert.public_bytes(serialization.Encoding.DER),verified_ca_cert=self.ca_cert)
    def test_two_stage_approval_activation_and_revocation(self):
        cert=self.leaf(); pin=cert.fingerprint(hashes.SHA256())
        self.assertFalse(self.g.read_allowed(pin))
        self.assertTrue(self.send());self.assertFalse(self.g.read_allowed(pin))
        self.assertTrue(self.activate(cert));self.assertTrue(self.g.read_allowed(pin))
        self.assertFalse(self.g.read_allowed(secrets.token_bytes(32)))
        self.g.revoke();self.assertFalse(self.g.read_allowed(pin));self.assertFalse(self.send())
    def test_wrong_signature_peer_webhook_and_device(self):
        self.assertFalse(self.send(signature="0"*64));self.assertFalse(self.send(ca_peer_pin=b"x"*32))
        self.assertFalse(self.send(webhook_id="wrong"))
        self.assertFalse(self.send(self.payload(attestationData={"permanentIdentifier":"other"})))
        self.assertFalse(self.send(self.payload(provisionerName="other")))
        self.assertTrue(self.send())
    def test_missing_attestation_duplicate_and_bad_csr(self):
        d=self.payload();del d["attestationData"];self.assertFalse(self.send(d))
        self.assertFalse(self.send(raw=b'{"timestamp":"a","timestamp":"b"}'))
        d=self.payload();d["x509CertificateRequest"]["publicKey"]=b64(spki(self.ca.public_key()))
        self.assertFalse(self.send(d));d=self.payload()
        raw=bytearray(base64.b64decode(d["x509CertificateRequest"]["raw"]));raw[-1]^=1
        d["x509CertificateRequest"]["raw"]=b64(raw);self.assertFalse(self.send(d))
    def test_expired_future_and_ticket(self):
        self.assertFalse(self.send(self.payload(timestamp=(self.now-timedelta(seconds=30)).isoformat().replace("+00:00","Z"))))
        self.assertFalse(self.send(self.payload(timestamp=(self.now+timedelta(seconds=1)).isoformat().replace("+00:00","Z"))))
        self.m+=60;self.assertFalse(self.send())
    def test_concurrent_replay_only_one_allowed(self):
        d=self.payload()
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
            result=list(ex.map(lambda _:self.send(d),range(8)))
        self.assertEqual(sum(result),1)
        self.g.revoke();self.g.approve_fixture();self.assertFalse(self.send(d))
    def test_wrong_leaf_key_usage_validity_and_subject(self):
        self.assertTrue(self.send())
        for leaf in (self.leaf(key=self.ca),self.leaf(hours=2),self.leaf(cn="wrong"),self.leaf(eku=ExtendedKeyUsageOID.SERVER_AUTH)):
            self.assertFalse(self.activate(leaf))
        self.assertTrue(self.activate(self.leaf()))
    def test_expiry_and_replacement_blocked(self):
        self.assertTrue(self.send());cert=self.leaf()
        self.assertTrue(self.activate(cert));self.assertFalse(self.activate(self.leaf()))
        with self.assertRaises(RuntimeError):self.g.approve_fixture()
        self.now+=timedelta(hours=1);self.assertFalse(self.g.read_allowed(cert.fingerprint(hashes.SHA256())))
    def test_revoke_between_approval_and_activation(self):
        self.assertTrue(self.send());self.g.revoke()
        self.assertFalse(self.activate(self.leaf()))
    def test_restart_and_close_fail_closed(self):
        self.assertTrue(self.send());cert=self.leaf();self.assertTrue(self.activate(cert))
        new=self.gate();self.addCleanup(new.close)
        self.assertFalse(new.read_allowed(cert.fingerprint(hashes.SHA256())))
        self.g.close();self.assertFalse(self.g.read_allowed(cert.fingerprint(hashes.SHA256())))
        with self.assertRaises(RuntimeError):self.g.approve_fixture()
if __name__=="__main__":unittest.main()

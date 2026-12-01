"""Synthetic CA webhook policy experiment, not an Apple verifier or CA.

No HTTP listener, production adapter, certificate issuance or real identifiers.
Uses the documented step-ca signed enriching CSR payload shape. Transport pin is
supplied by the test harness; no client-controlled header is a TLS proof.
"""
import base64
import hashlib
import hmac
import json
import re
import threading
import time
from datetime import datetime, timezone
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID, ExtendedKeyUsageOID

PROVISIONER="synthetic-apple-only"
DEVICE="fixture-owner-device"
MAX_BODY=65536

def _same(a,b):
    return isinstance(a,bytes) and isinstance(b,bytes) and hmac.compare_digest(a,b)

def _spki(key):
    return key.public_bytes(serialization.Encoding.DER,serialization.PublicFormat.SubjectPublicKeyInfo)

def _unique(pairs):
    out={}
    for k,v in pairs:
        if k in out: raise ValueError("duplicate member")
        out[k]=v
    return out

def _der(value):
    if not isinstance(value,str) or len(value)>MAX_BODY:
        raise ValueError("invalid encoding")
    raw=base64.b64decode(value,validate=True)
    if base64.b64encode(raw).decode()!=value: raise ValueError("invalid encoding")
    return raw

class IssuanceLab:
    def __init__(self,*,secret,webhook_id,ca_peer_pin,wall=lambda:datetime.now(timezone.utc),mono=time.monotonic):
        if not isinstance(secret,bytes) or len(secret)<32 or not isinstance(webhook_id,str) or not webhook_id:
            raise ValueError("fixture webhook configuration")
        if not isinstance(ca_peer_pin,bytes) or len(ca_peer_pin)!=32: raise ValueError("fixture CA pin")
        self._secret=secret; self._id=webhook_id; self._ca_pin=ca_peer_pin
        self._wall=wall; self._mono=mono; self._lock=threading.RLock()
        self._ticket=None; self._pending=None; self._active=None; self._closed=False
        self._seen=set(); self._epoch=0

    def approve_fixture(self):
        # Local-only fixture action. Never an HTTP route. No real serial accepted.
        with self._lock:
            if self._closed or self._ticket is not None or self._pending is not None or self._active is not None:
                raise RuntimeError("approval unavailable")
            now=self._mono()
            if not isinstance(now,(int,float)) or not 0<=now<float("inf"): raise RuntimeError("clock invalid")
            self._ticket=(self._epoch,now)

    def revoke(self):
        with self._lock:
            self._epoch+=1; self._ticket=None; self._pending=None; self._active=None

    def close(self):
        with self._lock:
            self.revoke(); self._closed=True

    def _fresh(self,stamp):
        if not isinstance(stamp,str) or len(stamp)>40 or not stamp.endswith("Z"):
            return False
        dt=datetime.fromisoformat(stamp[:-1]+"+00:00")
        now=self._wall()
        return now.tzinfo is not None and 0<=(now-dt).total_seconds()<30

    def _elapsed(self,started,limit):
        return 0<=self._mono()-started<limit

    def authorize_csr(self,body,*,signature,webhook_id,ca_peer_pin):
        # Returns only allow/deny. Never logs raw payload, device, secret or CSR.
        with self._lock:
            try:
                if self._closed or self._ticket is None or self._pending is not None or self._active is not None:
                    raise ValueError()
                if webhook_id!=self._id or not _same(ca_peer_pin,self._ca_pin): raise ValueError()
                if not isinstance(body,bytes) or not 0<len(body)<=MAX_BODY: raise ValueError()
                if not isinstance(signature,str) or not re.fullmatch("[0-9a-f]{64}",signature): raise ValueError()
                expected=hmac.digest(self._secret,body,"sha256")
                if not _same(bytes.fromhex(signature),expected): raise ValueError()
                replay=hashlib.sha256(body).digest()
                if replay in self._seen or len(self._seen)>=256: raise ValueError()
                obj=json.loads(body,object_pairs_hook=_unique)
                if set(obj)!={"timestamp","provisionerName","attestationData","x509CertificateRequest"}: raise ValueError()
                if obj["provisionerName"]!=PROVISIONER or not self._fresh(obj["timestamp"]): raise ValueError()
                if obj["attestationData"]!={"permanentIdentifier":DEVICE}: raise ValueError()
                req=obj["x509CertificateRequest"]
                # This reduced schema is a fixture, not claimed to accept all Go fields.
                if set(req)!={"raw","publicKey","publicKeyAlgorithm"} or req["publicKeyAlgorithm"]!="ECDSA": raise ValueError()
                csr=x509.load_der_x509_csr(_der(req["raw"]))
                key=csr.public_key()
                if not isinstance(key,ec.EllipticCurvePublicKey) or not isinstance(key.curve,ec.SECP256R1): raise ValueError()
                spki=_spki(key)
                if not csr.is_signature_valid or not _same(spki,_der(req["publicKey"])): raise ValueError()
                if csr.subject!=x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,DEVICE)]) or len(csr.extensions)!=0:
                    raise ValueError()
                epoch,started=self._ticket
                if epoch!=self._epoch or not self._elapsed(started,60): raise ValueError()
                self._seen.add(replay)
                self._ticket=None
                self._pending=(epoch,self._mono(),hashlib.sha256(spki).digest())
                return {"allow":True}
            except Exception:
                return {"allow":False}

    def activate_fixture(self,cert_der,*,verified_ca_cert):
        """Local fixture activation only. Independently verify issued leaf.
        The supplied fixture CA is not a real attestation trust anchor.
        """
        with self._lock:
            if self._closed or self._pending is None or self._active is not None:
                return False
            epoch,started,spki_hash=self._pending
            try:
                if epoch!=self._epoch or not self._elapsed(started,60): raise ValueError()
                if not isinstance(cert_der,bytes) or not 0<len(cert_der)<=MAX_BODY: raise ValueError()
                if not _same(verified_ca_cert.fingerprint(hashes.SHA256()),self._ca_pin): raise ValueError()
                cert=x509.load_der_x509_certificate(cert_der)
                cert.verify_directly_issued_by(verified_ca_cert)
                if cert.subject!=x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,DEVICE)]): raise ValueError()
                if not _same(hashlib.sha256(_spki(cert.public_key())).digest(),spki_hash): raise ValueError()
                now=self._wall()
                if not cert.not_valid_before_utc<=now<cert.not_valid_after_utc: raise ValueError()
                if (cert.not_valid_after_utc-cert.not_valid_before_utc).total_seconds()>3600: raise ValueError()
                bc=cert.extensions.get_extension_for_class(x509.BasicConstraints).value
                eku=cert.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value
                ku=cert.extensions.get_extension_for_class(x509.KeyUsage).value
                if bc.ca or set(eku)!={ExtendedKeyUsageOID.CLIENT_AUTH} or not ku.digital_signature or ku.key_cert_sign or ku.crl_sign:
                    raise ValueError()
                if {e.oid for e in cert.extensions}!={x509.ExtensionOID.BASIC_CONSTRAINTS,x509.ExtensionOID.EXTENDED_KEY_USAGE,x509.ExtensionOID.KEY_USAGE}:
                    raise ValueError()
                self._active=(epoch,cert.fingerprint(hashes.SHA256()),cert.not_valid_after_utc)
                self._pending=None
                return True
            except Exception:
                return False

    def read_allowed(self,verified_tls_leaf_pin):
        # Caller must independently verify TLS. No production caller exists.
        with self._lock:
            try:
                return bool(not self._closed and self._active is not None and
                    self._active[0]==self._epoch and _same(verified_tls_leaf_pin,self._active[1]) and
                    self._wall()<self._active[2])
            except Exception:
                return False

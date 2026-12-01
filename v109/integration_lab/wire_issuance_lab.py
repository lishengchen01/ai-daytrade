"""Isolated step-ca v0.30.2 wire candidate; not real Apple attestation.

Two separate HMAC hooks and actual TLS peer certificate. No signing endpoint.
The authorizing webhook contains an unsigned template, never a signed DER leaf.
A later, locally approved activation independently checks the issued certificate.
"""
import hashlib
import hmac
import json
import re
import ssl
from datetime import datetime
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from cryptography import x509
from cryptography.hazmat.primitives import hashes
from v109.integration_lab.issuance_lab import DEVICE,PROVISIONER,MAX_BODY,_unique,_der,_same
from v109.integration_lab.persistent_issuance_lab import PersistentIssuanceLab

CSR_FIELDS=set("version subject rawSubject dnsNames emailAddresses ipAddresses uris sans extensions keyUsage extKeyUsage unknownExtKeyUsage basicConstraints signatureAlgorithm raw publicKey publicKeyAlgorithm".split())
CERT_FIELDS=set("version subject rawSubject issuer serialNumber dnsNames emailAddresses ipAddresses uris sans extensions keyUsage extKeyUsage unknownExtKeyUsage subjectKeyId authorityKeyId ocspServer issuingCertificateURL crlDistributionPoints policyIdentifiers basicConstraints nameConstraints signatureAlgorithm publicKey publicKeyAlgorithm notBefore notAfter raw".split())
EMPTY_FIELDS=("dnsNames","emailAddresses","ipAddresses","uris","sans","extensions","unknownExtKeyUsage","ocspServer","issuingCertificateURL","crlDistributionPoints","policyIdentifiers","nameConstraints","rawSubject","subjectKeyId","authorityKeyId")
def _time(s):
    if not isinstance(s,str) or len(s)>40 or not s.endswith("Z"): raise ValueError()
    return datetime.fromisoformat(s[:-1]+"+00:00")

class WireIssuanceLab(PersistentIssuanceLab):
    def __init__(self,path,*,final_secret,final_id,tls_peer_pin,**kwargs):
        super().__init__(path,**kwargs)
        if not isinstance(final_secret,bytes) or len(final_secret)<32 or _same(final_secret,self._secret):
            raise ValueError("separate final hook secret required")
        if not isinstance(final_id,str) or not final_id or final_id==self._id:
            raise ValueError("separate final hook identity required")
        if not isinstance(tls_peer_pin,bytes) or len(tls_peer_pin)!=32: raise ValueError("TLS pin required")
        self._final_secret=final_secret; self._final_id=final_id; self._tls_pin=tls_peer_pin
        self._final=None

    def _parse(self,body,signature,hook,peer,final=False):
        if not _same(peer,self._tls_pin) or hook!=(self._final_id if final else self._id): raise ValueError()
        if not isinstance(body,bytes) or not 0<len(body)<=MAX_BODY: raise ValueError()
        if not isinstance(signature,str) or not re.fullmatch("[0-9a-f]{64}",signature): raise ValueError()
        if not _same(bytes.fromhex(signature),hmac.digest(self._final_secret if final else self._secret,body,"sha256")): raise ValueError()
        obj=json.loads(body,object_pairs_hook=_unique)
        field="x509Certificate" if final else "x509CertificateRequest"
        if set(obj)!={"timestamp","provisionerName","attestationData",field}: raise ValueError()
        if obj["provisionerName"]!=PROVISIONER or obj["attestationData"]!={"permanentIdentifier":DEVICE} or not self._fresh(obj["timestamp"]): raise ValueError()
        x=obj[field]
        if not isinstance(x,dict) or set(x)!=(CERT_FIELDS if final else CSR_FIELDS): raise ValueError()
        if x["publicKeyAlgorithm"]!="ECDSA" or x["subject"]!={"commonName":DEVICE}: raise ValueError()
        return obj,x

    def enrich(self,body,*,signature,hook,peer):
        try:
            obj,x=self._parse(body,signature,hook,peer)
            # DER CSR remains authoritative for signature, exact subject, extensions,
            # and public key. Never grant data access via enrichment alone.
            reduced=dict(obj,x509CertificateRequest={k:x[k] for k in ("raw","publicKey","publicKeyAlgorithm")})
            raw=json.dumps(reduced,separators=(",",":")).encode()
            return super().authorize_csr(raw,signature=hmac.digest(self._secret,raw,"sha256").hex(),
                webhook_id=self._id,ca_peer_pin=self._ca_pin)
        except Exception:
            return {"allow":False}

    def authorize_csr(self,*args,**kwargs):
        # No reduced-fixture public bypass through this adapter.
        return {"allow":False}

    def final_authorize(self,body,*,signature,hook,peer):
        with self._lock:
            try:
                _,x=self._parse(body,signature,hook,peer,True)
                if x["raw"] is not None or x["keyUsage"]!=["digitalSignature"] or x["extKeyUsage"]!=["clientAuth"]:
                    raise ValueError()
                if x["basicConstraints"]!={"isCA":False,"maxPathLen":-1} or x["issuer"]!={} or x["serialNumber"] is not None:
                    raise ValueError()
                if any(x[k] not in (None,[], "") for k in EMPTY_FIELDS): raise ValueError()
                if x["version"] not in (0,3) or x["signatureAlgorithm"] not in ("",None): raise ValueError()
                nb,na=_time(x["notBefore"]),_time(x["notAfter"])
                now=self._wall()
                if not nb<=now<na or not 0<(na-nb).total_seconds()<=3600: raise ValueError()
                with self._transaction() as db:
                    e,p,_=self._state(db)
                    if self._closed or self._lease!=e or p!="pending" or self._pending is None or self._final is not None: raise ValueError()
                    if not self._elapsed(self._pending[1],60): raise ValueError()
                    if not _same(hashlib.sha256(_der(x["publicKey"])).digest(),self._pending[2]): raise ValueError()
                    self._mark(db,"final",hashlib.sha256(body).digest())
                    self._final=(e,nb,na)
                return {"allow":True}
            except Exception:
                self._final=None
                # A failed final request is fatal to the pending local lease.
                self._drop_local()
                return {"allow":False}

    def activate_fixture(self,cert_der,**kwargs):
        with self._lock:
            try:
                cert=x509.load_der_x509_certificate(cert_der)
                if self._final!=(self._lease,cert.not_valid_before_utc,cert.not_valid_after_utc):
                    return False
                ku=cert.extensions.get_extension_for_class(x509.KeyUsage).value
                if ku.content_commitment or ku.key_encipherment or ku.data_encipherment or ku.key_agreement:
                    return False
                return super().activate_fixture(cert_der,**kwargs)
            except Exception:
                return False

    def revoke(self):
        with self._lock:
            self._final=None
            super().revoke()

def make_wire_lab(issuer,*,server_cert,server_key,test_ca):
    if type(issuer) is not WireIssuanceLab: raise ValueError("wire fixture only")
    ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version=ssl.TLSVersion.TLSv1_3
    ctx.load_cert_chain(server_cert,server_key)
    ctx.load_verify_locations(cafile=test_ca)
    ctx.verify_mode=ssl.CERT_REQUIRED
    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            self.request.settimeout(4);super().setup()
        def log_message(self,*_): pass
        def reply(self,allow=False):
            raw=json.dumps({"allow":allow}).encode()
            self.send_response(200)
            self.send_header("Content-Type","application/json")
            self.send_header("Cache-Control","no-store")
            self.send_header("Content-Length",str(len(raw)))
            self.end_headers();self.wfile.write(raw)
        def do_GET(self): self.reply()
        def do_POST(self):
            try:
                if self.path not in ("/enrich","/authorize") or self.headers.get_all("Host")!=["127.0.0.1:"+str(self.server.server_port)]:
                    raise ValueError()
                if self.headers.get("Transfer-Encoding") is not None: raise ValueError()
                # step-ca does not necessarily send Content-Type.
                def one(k):
                    vals=self.headers.get_all(k)
                    if not vals or len(vals)!=1: raise ValueError()
                    return vals[0]
                size=one("Content-Length")
                if not size.isdigit() or not 0<int(size)<=MAX_BODY: raise ValueError()
                body=self.rfile.read(int(size))
                if len(body)!=int(size): raise ValueError()
                der=self.connection.getpeercert(binary_form=True)
                if not der: raise ValueError()
                fn=issuer.enrich if self.path=="/enrich" else issuer.final_authorize
                allow=fn(body,signature=one("X-Smallstep-Signature"),
                    hook=one("X-Smallstep-Webhook-ID"),peer=hashlib.sha256(der).digest())["allow"]
            except Exception:
                allow=False
            self.reply(allow)
    s=ThreadingHTTPServer(("127.0.0.1",0),Handler)
    try:s.socket=ctx.wrap_socket(s.socket,server_side=True)
    except Exception:s.server_close();raise
    return s

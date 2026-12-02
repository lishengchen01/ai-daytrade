"""Offline, narrow iPhone ACME enrollment profile review; not an installer.
Accepts already decoded, trusted-local profile content, never claims attestation.
No networking, credential issuance, profile signing, or market data.
"""
import hashlib
import hmac
import re
from urllib.parse import urlsplit
from uuid import UUID
from cryptography import x509
from cryptography.hazmat.primitives import serialization

ROOT="com.apple.security.root"
ACME="com.apple.security.acme"
CLIENT_AUTH="1.3.6.1.5.5.7.3.2"
COMMON={"PayloadType","PayloadVersion","PayloadIdentifier","PayloadUUID","PayloadDisplayName"}
TOP=COMMON|{"PayloadContent","PayloadRemovalDisallowed"}
ACME_FIELDS=COMMON|{"DirectoryURL","ClientIdentifier","KeyType","KeySize","HardwareBound","Attest","Subject","UsageFlags","ExtendedKeyUsage"}
ROOT_FIELDS=COMMON|{"PayloadContent"}

def _common(p,kind,allowed):
    if not isinstance(p,dict) or not COMMON<=p.keys()<=allowed: return False
    if p["PayloadType"]!=kind or type(p["PayloadVersion"]) is not int or p["PayloadVersion"]!=1:return False
    if not all(isinstance(p[k],str) and 0<len(p[k])<=256 for k in ("PayloadUUID","PayloadIdentifier","PayloadDisplayName")):return False
    if not re.fullmatch(r"[A-Za-z0-9.-]+",p["PayloadIdentifier"]):return False
    return str(UUID(p["PayloadUUID"]))==p["PayloadUUID"].lower()

def _directory(url):
    if not isinstance(url,str) or not 0<len(url)<=1024 or any(ord(c)<33 or ord(c)>126 for c in url):return False
    u=urlsplit(url)
    return (u.scheme=="https" and u.hostname is not None and "." in u.hostname
            and not u.username and not u.password and not u.query and not u.fragment
            and u.path=="/acme/owner-device/directory" and u.port in (None,443))

def review(profile,*,expected_directory,expected_device,expected_root_sha256):
    """Returns only fixed diagnostic codes, never serial, URL or certificate bytes.

    This intentionally supports a narrow project profile: removable root + ACME,
    P-256 hardware bound, client auth only, no management/VPN/proxy payloads.
    Caller supplies independently checked intended directory, device and CA pin.
    No inference that caller-provided identifiers prove a device or permission.
    No approval of deployment, CA config, signed profile or issued certificate.
    """
    def blocked(code):return {"status":code,"install_approved":False,"hardware_verified":False}
    try:
        if not _directory(expected_directory) or not isinstance(expected_device,str) or not re.fullmatch(r"[A-Za-z0-9-]{6,128}",expected_device) or not isinstance(expected_root_sha256,bytes) or len(expected_root_sha256)!=32:
            return blocked("expected_inputs_invalid")
        if not _common(profile,"Configuration",TOP) or profile.get("PayloadRemovalDisallowed") is not False:
            return blocked("profile_scope_blocked")
        contents=profile["PayloadContent"]
        if not isinstance(contents,list) or len(contents)!=2 or not all(isinstance(p,dict) for p in contents):
            return blocked("payload_scope_blocked")
        if {p.get("PayloadType") for p in contents}!={ROOT,ACME}:return blocked("payload_scope_blocked")
        root=next(p for p in contents if p["PayloadType"]==ROOT)
        acme=next(p for p in contents if p["PayloadType"]==ACME)
        if not _common(root,ROOT,ROOT_FIELDS) or not _common(acme,ACME,ACME_FIELDS):
            return blocked("payload_schema_blocked")
        if len({p["PayloadUUID"].lower() for p in (profile,root,acme)})!=3 or len({p["PayloadIdentifier"] for p in (profile,root,acme)})!=3:
            return blocked("payload_identity_blocked")
        raw=root["PayloadContent"]
        if not isinstance(raw,bytes) or not 0<len(raw)<=16384:return blocked("root_blocked")
        cert=x509.load_der_x509_certificate(raw)
        if cert.public_bytes(serialization.Encoding.DER)!=raw or not hmac.compare_digest(hashlib.sha256(raw).digest(),expected_root_sha256):
            return blocked("root_blocked")
        cert.verify_directly_issued_by(cert)
        if not cert.extensions.get_extension_for_class(x509.BasicConstraints).value.ca or not cert.extensions.get_extension_for_class(x509.KeyUsage).value.key_cert_sign:
            return blocked("root_blocked")
        if acme.get("DirectoryURL")!=expected_directory or acme.get("ClientIdentifier")!=expected_device:
            return blocked("binding_blocked")
        if (acme.get("KeyType")!="ECSECPrimeRandom" or type(acme.get("KeySize")) is not int or acme["KeySize"]!=256
            or acme.get("HardwareBound") is not True or acme.get("Attest") is not True):
            return blocked("hardware_request_blocked")
        if (acme.get("Subject")!=[[["CN",expected_device]]] or type(acme.get("UsageFlags")) is not int
            or acme["UsageFlags"]!=1 or acme.get("ExtendedKeyUsage")!=[CLIENT_AUTH]):
            return blocked("certificate_request_blocked")
        return blocked("profile_fields_match_only")
    except Exception:
        return blocked("malformed_or_unverified_profile")

import copy
import hashlib
import unittest
import uuid
from datetime import datetime,timedelta,timezone
from cryptography import x509
from cryptography.hazmat.primitives import hashes,serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from v109.integration_lab.enrollment_profile_review import review,ROOT,ACME,CLIENT_AUTH

class ProfileReviewTests(unittest.TestCase):
    def setUp(self):
        def base(kind):
            uid=str(uuid.uuid4())
            return dict(PayloadType=kind,PayloadVersion=1,PayloadIdentifier="fixture."+uid,PayloadUUID=uid,PayloadDisplayName="Fixture")
        key=ec.generate_private_key(ec.SECP256R1())
        n=x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,"Fixture root")])
        now=datetime.now(timezone.utc)
        cert=x509.CertificateBuilder().subject_name(n).issuer_name(n).public_key(key.public_key()).serial_number(1).not_valid_before(now-timedelta(minutes=1)).not_valid_after(now+timedelta(hours=1)).add_extension(x509.BasicConstraints(ca=True,path_length=0),True).add_extension(x509.KeyUsage(False,False,False,False,False,True,True,False,False),True).sign(key,hashes.SHA256())
        raw=cert.public_bytes(serialization.Encoding.DER)
        self.args=dict(expected_directory="https://ca.example.invalid/acme/owner-device/directory",expected_device="fixture-owner-123",expected_root_sha256=hashlib.sha256(raw).digest())
        root=dict(base(ROOT),PayloadContent=raw)
        acme=dict(base(ACME),DirectoryURL=self.args["expected_directory"],ClientIdentifier=self.args["expected_device"],KeyType="ECSECPrimeRandom",KeySize=256,HardwareBound=True,Attest=True,Subject=[[["CN",self.args["expected_device"]]]],UsageFlags=1,ExtendedKeyUsage=[CLIENT_AUTH])
        self.profile=dict(base("Configuration"),PayloadContent=[root,acme],PayloadRemovalDisallowed=False)
    def assert_state(self,expected,profile=None,**kw):
        r=review(self.profile if profile is None else profile,**dict(self.args,**kw))
        self.assertEqual(r,dict(status=expected,install_approved=False,hardware_verified=False))
    def test_matching_fields_not_approval(self):
        self.assert_state("profile_fields_match_only")
    def test_extra_payload_and_nonremovable(self):
        x=copy.deepcopy(self.profile);x["PayloadContent"].append({"PayloadType":"com.apple.mdm"})
        self.assert_state("payload_scope_blocked",x)
        x=copy.deepcopy(self.profile);x["PayloadRemovalDisallowed"]=True
        self.assert_state("profile_scope_blocked",x)
    def test_root_pin_and_identity(self):
        self.assert_state("root_blocked",expected_root_sha256=b"x"*32)
        x=copy.deepcopy(self.profile);x["PayloadContent"][1]["PayloadUUID"]=x["PayloadUUID"]
        self.assert_state("payload_identity_blocked",x)
    def test_wrong_device_and_directory(self):
        self.assert_state("binding_blocked",expected_device="fixture-other-123")
        self.assert_state("binding_blocked",expected_directory="https://other.example.invalid/acme/owner-device/directory")
        self.assert_state("expected_inputs_invalid",expected_directory="http://ca.example.invalid/acme/owner-device/directory")
    def test_no_hardware_or_attestation_downgrade(self):
        for field,value in (("HardwareBound",False),("Attest",False),("KeySize",384),("KeyType","RSA")):
            x=copy.deepcopy(self.profile);x["PayloadContent"][1][field]=value
            self.assert_state("hardware_request_blocked",x)
    def test_client_only_and_unknown_fields(self):
        x=copy.deepcopy(self.profile);x["PayloadContent"][1]["ExtendedKeyUsage"].append("1.3.6.1.5.5.7.3.1")
        self.assert_state("certificate_request_blocked",x)
        x=copy.deepcopy(self.profile);x["PayloadContent"][1]["SubjectAltName"]={"dNSName":"other.invalid"}
        self.assert_state("payload_schema_blocked",x)
if __name__=="__main__":unittest.main()

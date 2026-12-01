"""Execute the pinned upstream Go serializer; synthetic attestation fields only."""
import json
import os
import subprocess
import unittest
from pathlib import Path
from v109.integration_lab import test_wire_issuance_lab as wire

class UpstreamSerializerTests(unittest.TestCase):
    setUpClass=classmethod(wire.WireTests.setUpClass.__func__)
    setUp=wire.WireTests.setUp
    gate=wire.WireTests.gate
    stop=wire.WireTests.stop
    payload=wire.WireTests.payload
    leaf=wire.WireTests.leaf
    activate=wire.WireTests.activate
    req=wire.WireTests.req

    def test_upstream_serializer_enrich_and_final(self):
        binary=Path(os.environ["DAYTRADE_UPSTREAM_SERIALIZER"])
        p=self.payload()
        args={"CSR":p["x509CertificateRequest"]["raw"],"Now":p["timestamp"]}
        r=subprocess.run([str(binary)],input=json.dumps(args),text=True,capture_output=True,timeout=15,check=True)
        enrich,final=json.loads(r.stdout)
        # Report field shape only (no key, ID, CSR or signature).
        print("upstream enrich fields:",sorted(enrich["x509CertificateRequest"]))
        print("upstream final fields:",sorted(final["x509Certificate"]))
        self.assertTrue(self.req("/enrich",enrich),"actual upstream enrichment serialization rejected")
        self.assertFalse(self.activate(self.leaf()))
        self.assertTrue(self.req("/authorize",final),"actual upstream authorization serialization rejected")
        self.assertTrue(self.activate(self.leaf()))

if __name__=="__main__": unittest.main()

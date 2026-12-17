"""Pure synthetic acceptance/security tests. No actual push or market API."""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from .live_handoff import (VolatileHandoff, attach_lookup, bridge_token,
                          publish_accepted, MARKER, MAX_ROWS, PORT, start_loopback)

ENDPOINT = "https://example.push.apple.com/synthetic-only"
FINGERPRINT = hashlib.sha256(ENDPOINT.encode()).hexdigest()
LOOKUP = "7" * 32

class HandoffTests(unittest.TestCase):
    def setUp(self):
        self.wall = 1800000000.0
        self.mono = 100.0
        self.bound = FINGERPRINT
        self.store = VolatileHandoff(lambda: self.bound, wall=lambda: self.wall,
                                    monotonic=lambda: self.mono)
        self.row = {"lookup": LOOKUP, "symbol": "9999", "direction":"SHORT_CONDITIONS",
                    "issuedAt": datetime.fromtimestamp(self.wall-10, timezone.utc).isoformat(),
                    "profile":"B", "fingerprint":FINGERPRINT}

    def test_allowlist_private_binding_and_identity(self):
        self.assertFalse(self.store.put({**self.row, "raw": "never"}))
        self.assertFalse(self.store.put({**self.row, "fingerprint":"0"*64}))
        self.assertTrue(self.store.put(self.row))
        self.assertIsNone(self.store.get("0"*32, ENDPOINT))
        self.assertIsNone(self.store.get(LOOKUP, ENDPOINT+"other"))
        self.assertIsNone(self.store.get(LOOKUP, "\ud800"))
        result = self.store.get(LOOKUP, ENDPOINT)
        self.assertEqual(result, {"symbol":"9999","direction":"SHORT_CONDITIONS",
                                 "issued":int((self.wall-10)*1000),"profile":"B","providerAccepted":True})
        self.assertFalse(self.store.put(self.row)) # no TTL renewal or duplicate
        self.bound = None
        self.assertIsNone(self.store.get(LOOKUP, ENDPOINT))
        self.bound = FINGERPRINT
        self.assertIsNone(self.store.get(LOOKUP, ENDPOINT))

    def test_exact_expiry_future_and_clock_rollback(self):
        self.assertFalse(self.store.put({**self.row,"issuedAt":datetime.fromtimestamp(self.wall+1, timezone.utc).isoformat()}))
        self.assertTrue(self.store.put(self.row))
        self.wall += 80
        self.mono += 80
        self.assertIsNone(self.store.get(LOOKUP, ENDPOINT))
        self.wall -= 10
        self.assertFalse(self.store.put(self.row))
        self.assertIsNone(self.store.get(LOOKUP, ENDPOINT))

    def test_monotonic_expiry_and_store_capacity(self):
        for i in range(MAX_ROWS+1):
            self.assertTrue(self.store.put({**self.row, "lookup":f"{i:032x}"}))
        self.assertIsNone(self.store.get("0"*32, ENDPOINT))
        last = f"{MAX_ROWS:032x}"
        self.assertIsNotNone(self.store.get(last, ENDPOINT))
        self.mono += 80
        self.assertIsNone(self.store.get(last, ENDPOINT))

    def test_marker_default_off_and_fixed_publication_target(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            payload = {"symbol":"9999","direction":"LONG_CONDITIONS","issuedAt":self.row["issuedAt"],"signalId":"synthetic"}
            self.assertIs(attach_lookup(payload, root), payload)
            self.assertFalse(publish_accepted(payload, FINGERPRINT, root))
            (root / MARKER).write_text(json.dumps({"schema":"live-handoff-v1","owner_approved":True,"enabled":True,"token":"a"*64}))
            self.assertEqual(bridge_token(root), "a"*64)
            copy = attach_lookup(payload, root)
            self.assertNotIn("handoffId", payload)
            self.assertRegex(copy["handoffId"], r"^[0-9a-f]{32}$")
            self.assertEqual(copy["issuedAt"], payload["issuedAt"])
            self.assertEqual(copy["signalId"], payload["signalId"])
            with patch("v108.live_handoff.HTTPConnection") as client:
                client.return_value.getresponse.return_value.status = 204
                self.assertTrue(publish_accepted(copy, FINGERPRINT, root))
                client.assert_called_once_with("127.0.0.1", PORT, timeout=0.4)
                args, kw = client.return_value.request.call_args
                self.assertEqual(args, ("POST", "/ingest"))
                self.assertNotIn("signalId", json.loads(kw["body"]))
            (root / MARKER).unlink()
            self.assertFalse(publish_accepted(copy, FINGERPRINT, root))

    def test_separate_loopback_ingress_token_and_origin(self):
        from http.client import HTTPConnection
        import time
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            token = "a"*64
            (root / MARKER).write_text(json.dumps({"schema":"live-handoff-v1","owner_approved":True,"enabled":True,"token":token}))
            store, close, port = start_loopback(root, token, lambda:FINGERPRINT, port=0)
            try:
                row = {**self.row,"issuedAt":datetime.fromtimestamp(time.time()-1,timezone.utc).isoformat()}
                def post(secret, origin=None):
                    c=HTTPConnection("127.0.0.1",port,timeout=2)
                    h={"Authorization":"Bearer "+secret,"Content-Type":"application/json"}
                    if origin: h["Origin"]=origin
                    try:
                        c.request("POST","/ingest",body=json.dumps(row),headers=h)
                        return c.getresponse().status
                    finally: c.close()
                self.assertEqual(post("b"*64),401)
                self.assertEqual(post(token,"https://example.invalid"),404)
                self.assertEqual(post(token),204)
                self.assertIsNotNone(store.get(LOOKUP,ENDPOINT))
                (root / MARKER).unlink()
                self.assertEqual(post(token),401)
            finally:
                close()

if __name__ == "__main__":
    unittest.main()

"""Synthetic Flask boundary checks; no real requests, network or Apple push."""
import os
import unittest
from unittest.mock import patch
from v1071.push_service import create_app
from v108.test_live_handoff import HandoffTests, ENDPOINT, LOOKUP

class PrivateHandoffRouteTests(unittest.TestCase):
    def test_only_owner_paired_read_no_public_ingest(self):
        fixture = HandoffTests()
        fixture.setUp()
        self.assertTrue(fixture.store.put(fixture.row))
        app = create_app(fixture.store).test_client()
        headers = {"Origin":"https://lishengchen01.github.io","Authorization":"Bearer "+"t"*48}
        path="/api/v1/active-notification"
        body={"lookup":LOOKUP,"endpoint":ENDPOINT}
        with patch.dict(os.environ,{"PUSH_PAIRING_TOKEN":"t"*48}):
            self.assertEqual(app.post(path,json=body).status_code,403)
            self.assertEqual(app.post(path,json=body,headers={"Origin":headers["Origin"]}).status_code,401)
            self.assertEqual(app.get(path,headers=headers).status_code,405)
            self.assertEqual(app.post("/ingest",json=fixture.row,headers=headers).status_code,404)
            self.assertEqual(app.post(path,json={**body,"endpoint":ENDPOINT+"x"},headers=headers).status_code,404)
            self.assertEqual(app.post(path,json={**body,"extra":True},headers=headers).status_code,404)
            good=app.post(path,json=body,headers=headers)
            self.assertEqual(good.status_code,200)
            self.assertEqual(good.headers["Cache-Control"],"no-store")
            self.assertEqual(good.json["schema"],"daytrade-live-handoff-v1")
            self.assertEqual(set(good.json["row"]),{"symbol","direction","issued","profile","providerAccepted"})
            fixture.wall+=80
            self.assertEqual(app.post(path,json=body,headers=headers).status_code,404)
            off=create_app().test_client().post(path,json=body,headers=headers)
            self.assertEqual(off.status_code,503)
            self.assertEqual(off.headers["Cache-Control"],"no-store")

import unittest, threading, json
from urllib.request import urlopen, Request
from urllib.error import HTTPError
from v109.integration_lab.server import make_server

class LabHTTP(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s,cls.token=make_server()
        cls.t=threading.Thread(target=cls.s.serve_forever,daemon=True);cls.t.start()
        cls.url="http://127.0.0.1:"+str(cls.s.server_port)
    @classmethod
    def tearDownClass(cls):
        cls.s.shutdown();cls.s.server_close();cls.t.join()
    def req(self,path,token=None,**kw):
        headers=kw.pop("headers",{})
        if token is not None: headers["X-Lab-Token"]=token
        return urlopen(Request(self.url+path,headers=headers,**kw),timeout=3)
    def read(self,d="all",s="qualified"):
        with self.req("/api/lab/candidates?direction="+d+"&scenario="+s,self.token) as r:
            self.assertEqual(r.headers["Cache-Control"],"no-store")
            return json.load(r)
    def test_fixture_and_blocked_plan(self):
        v=self.read()
        self.assertEqual(v["mode"],"synthetic-only")
        self.assertEqual(v["status"],"qualified_read_only")
        self.assertEqual(v["approved_lots"],0);self.assertFalse(v["order_allowed"])
        self.assertEqual(v["plan_status"],"not_connected")
        self.assertEqual(len(v["candidates"]),1)
        self.assertNotIn("price",v["candidates"][0])
    def test_plan_transport(self):
        v=self.read()
        p=v["plan_preview"]
        self.assertEqual(p["status"],"research_preview")
        self.assertEqual(p["signal_id"],v["candidates"][0]["signalId"])
        self.assertEqual(p["expires_at"],v["candidates"][0]["expiresAt"])
        self.assertEqual(p["approved_lots"],0)
    def test_short_plan_transport(self):
        v=self.read("short","qualified_short")
        self.assertEqual(v["plan_preview"]["direction"],"short")
        self.assertEqual(v["plan_preview"]["status"],"research_preview")
    def test_missing_account_plan(self):
        v=self.read(s="account_blocked")
        self.assertEqual(v["status"],"qualified_read_only")
        self.assertEqual(v["plan_preview"]["status"],"risk_or_account_blocked")
        self.assertNotIn("limit_cents",v["plan_preview"])
    def test_no_plan_on_invalid_or_empty_scan(self):
        for s in ("empty","expired","data_blocked","authorization_blocked","scan_unavailable","outside"):
            self.assertIsNone(self.read(s=s)["plan_preview"])
    def test_manual_guide_transport(self):
        for scenario,state in (("qualified","entry_example"),("filled_long","protection_example"),("filled_short","protection_example"),("partial_fill","odd_lot_review"),("pending_entry","pending_entry_review"),("existing_protection","existing_protection_review"),("position_expired","position_requires_review"),("position_unverified","position_unverified")):
            g=self.read(s=scenario)["manual_guide"]
            self.assertEqual(g["state"],state)
            self.assertEqual(g["approved_lots"],0)
            self.assertFalse(g["order_allowed"])
    def test_guide_auth_block(self):
        self.assertIsNone(self.read(s="authorization_blocked")["manual_guide"])
    def test_direction(self):
        self.assertEqual(self.read("short")["status"],"no_candidates")
        self.assertEqual(self.read("long")["status"],"qualified_read_only")
    def test_states(self):
        for scenario,status in dict(empty="no_candidates",expired="scan_stale",data_blocked="data_blocked",scan_unavailable="scan_unavailable",outside="outside_or_unverified_session",authorization_blocked="authorization_blocked").items():
            with self.subTest(scenario=scenario):
                v=self.read(s=scenario);self.assertEqual(v["status"],status);self.assertEqual(v["candidates"],[])
    def test_auth(self):
        for token in (None,"bad"):
            with self.assertRaises(HTTPError) as e:self.req("/api/lab/candidates?direction=all&scenario=qualified",token)
            self.assertEqual(e.exception.code,403)
    def test_origin(self):
        with self.assertRaises(HTTPError) as e:self.req("/api/lab/candidates?direction=all&scenario=qualified",self.token,headers={"Origin":"https://example.invalid"})
        self.assertEqual(e.exception.code,403)
    def test_query(self):
        for q in ("direction=bad&scenario=qualified","direction=all&scenario=qualified&owner_verified=true","direction=all&direction=long&scenario=qualified"):
            with self.assertRaises(HTTPError) as e:self.req("/api/lab/candidates?"+q,self.token)
            self.assertEqual(e.exception.code,400)
    def test_read_only(self):
        with self.assertRaises(HTTPError) as e:self.req("/api/lab/candidates",self.token,data=b"{}",method="POST")
        self.assertEqual(e.exception.code,405)
    def test_html(self):
        with self.req("/") as r:
            body=r.read().decode();self.assertIn("合成整合實驗",body);self.assertIn("plan-preview",body)
    def test_host(self):
        with self.assertRaises(HTTPError) as e:self.req("/",headers={"Host":"example.invalid"})
        self.assertEqual(e.exception.code,403)
if __name__=="__main__":unittest.main()

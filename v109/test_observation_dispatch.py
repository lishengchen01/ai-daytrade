"""Actual local dispatcher and sender with temporary SQLite and stubbed network.
No real phone, secrets, market API, or Apple network is used.
"""
from datetime import datetime,timedelta
from contextlib import closing
from pathlib import Path
import hashlib,json,os,sqlite3,tempfile,unittest
from unittest.mock import patch
from v1071.strategy import TW
from v1071 import push_service
from v108.local_dispatch import dispatch_from_private_audit
from v108.signal_bridge import OBSERVATION_CHECKS,REQUIRED_CHECKS
from v109.test_scanner_coverage_candidate import NOW

class FixedDate(datetime):
    @classmethod
    def now(cls,tz=None):
        return NOW.astimezone(tz) if tz else NOW.replace(tzinfo=None)

class DispatchTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.db=self.root/"push.sqlite3"
        self.cfg=self.root/"notify.json"
        self.endpoint="https://web.push.apple.com/fixture-only"
        self.fp=hashlib.sha256(self.endpoint.encode()).hexdigest()
        self.cfg.write_text(json.dumps(dict(mode="private-owner-alerts",enabled=True,personal_fugle_use_confirmed=True,
            broker_permission_verified=True,broker_sell_first_verified=True,iphone_connection_test_confirmed=True,
            vapid_subject="mailto:fixture@example.invalid",device_sha256=self.fp)))
        (self.root/"vapid-private.pem").write_text("fixture not a key")
        with patch.dict(os.environ,{"DAYTRADE_DB_PATH":str(self.db)}):
            with closing(push_service.connect_db()) as db,db:
                db.execute("INSERT INTO subscriptions VALUES(?,?,?,?)",(self.endpoint,"A"*87,"B"*22,NOW.isoformat()))
        self.c=dict(symbol="9999",direction="LONG_CONDITIONS",sample=False,at=NOW.isoformat(),
                    checks={k:True for k in OBSERVATION_CHECKS},strategy_profile="C")
    def dispatch(self,signals,**kwargs):
        return dispatch_from_private_audit(dict(status="completed",verified_signals=signals),now=NOW,
            clock_source=lambda:NOW,config_path=self.cfg,private_root=self.root,allow_balanced=True,allow_observation=True,**kwargs)
    def test_real_dispatch_sender_c_then_a(self):
        with patch("v108.coverage_release.observation_allowed",return_value=True),patch.object(push_service,"datetime",FixedDate),patch("pywebpush.webpush") as send:
            c=self.dispatch([self.c]);self.assertEqual(c["notifications_sent"],1)
            payload=json.loads(send.call_args.kwargs["data"])
            self.assertEqual(set(payload),{"schema","type","verified","sample","symbol","direction","signalId","issuedAt","strategyProfile"})
            self.assertEqual(payload["type"],"strategy-observation");self.assertEqual(payload["strategyProfile"],"C")
            self.assertEqual(send.call_args.kwargs["ttl"],90)
            self.assertEqual(self.dispatch([self.c])["attempted_alerts"],0)
            a=dict(self.c,checks={k:True for k in REQUIRED_CHECKS});a.pop("strategy_profile")
            self.assertEqual(self.dispatch([a])["notifications_sent"],1)
            self.assertEqual(json.loads(send.call_args.kwargs["data"])["type"],"strategy-signal")
            self.assertEqual(send.call_count,2)
    def test_missing_grant_and_revocation_before_reservation(self):
        with patch("v108.coverage_release.observation_allowed",return_value=False),patch("pywebpush.webpush") as send:
            self.assertEqual(self.dispatch([self.c])["push_ready_count"],0)
            send.assert_not_called()
        with patch("v108.coverage_release.observation_allowed",side_effect=[True,False]),patch("pywebpush.webpush") as send:
            self.assertEqual(self.dispatch([self.c])["attempted_alerts"],0)
            send.assert_not_called()
    def test_backend_independent_gate(self):
        from v108.signal_bridge import prepare_private_push_payloads
        p=prepare_private_push_payloads([self.c],now=NOW,allow_balanced=True,allow_observation=True)[0]
        with patch("v108.coverage_release.observation_allowed",return_value=True),patch.object(push_service,"datetime",FixedDate),patch("pywebpush.webpush") as send,patch.dict(os.environ,{"WEBPUSH_DERIVED_SIGNAL_ALLOWED":"YES","DAYTRADE_DB_PATH":str(self.db),"VAPID_PRIVATE_KEY_PATH":str(self.root/"vapid-private.pem"),"VAPID_SUBJECT":"mailto:fixture@example.invalid"}):
            self.assertEqual(push_service.deliver(p,only_endpoint_sha256=self.fp),0)
            self.assertEqual(push_service.deliver(dict(p,signalId="invalid"),only_endpoint_sha256=self.fp,allow_observation=True),0)
            self.assertEqual(push_service.deliver(p,only_endpoint_sha256="0"*64,allow_observation=True),0)
            send.assert_not_called()
        with patch("v108.coverage_release.observation_allowed",return_value=False),patch("pywebpush.webpush") as send:
            self.assertEqual(push_service.deliver(p,only_endpoint_sha256=self.fp,allow_observation=True),0)
            send.assert_not_called()

if __name__=="__main__":unittest.main()

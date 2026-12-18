"""Offline end-to-end scan, bridge and release date; never calls real push."""
import json, os, tempfile, unittest
from pathlib import Path
from datetime import timedelta
from unittest.mock import patch
from v109.test_scanner_coverage_candidate import AffordableMixin, FakeClient, NOW, DAY, DAILY, CFG
from v1071.scanner import scan_real, _candidate_rows
from v108.signal_bridge import prepare_private_push_payloads, BALANCED_CHECKS
from v108.coverage_release import selected_balanced_slot
from v108 import shadow_loop as shadow
from v1071.audit_live import audit_once

class Narrow(FakeClient):
    @property
    def requests_made(self): return len(self.calls)
    def minute_candles(self,s):
        out=super().minute_candles(s)
        for bar in out["data"]:
            for field in ("open","high","low","close"):
                bar[field]=100+(bar[field]-100)*.5
            if bar["volume"]==300:bar["volume"]=120
        return out

class AffordableNarrow(AffordableMixin, Narrow):
    pass

class BalancedReleaseTests(unittest.TestCase):
    def scan(self,c,**kw):
        with patch.dict(os.environ,{"FUGLE_PRIVATE_USE_CONFIRMED":"YES"}):
            return scan_real(CFG,client=c,now=NOW,daily=DAILY,clock=lambda:NOW,**kw)[0]
    def test_both_directions_and_bridge_rejects_without_explicit_optin(self):
        for d,expected in ((1,"LONG_CONDITIONS"),(-1,"SHORT_CONDITIONS")):
            self.assertEqual(self.scan(Narrow(direction=d),coverage_slot=0),[])
            c=AffordableNarrow(direction=d)
            out=self.scan(c,coverage_slot=0,balanced=True)
            self.assertEqual(len(out),5)
            self.assertLessEqual(len(c.calls),45)
            self.assertTrue(all(s["direction"]==expected and set(s["checks"])==BALANCED_CHECKS for s in out))
            self.assertEqual(prepare_private_push_payloads(out,now=NOW),[])
            p=prepare_private_push_payloads(out,now=NOW,allow_balanced=True)
            self.assertEqual(len(p),5)
            self.assertTrue(all(x["strategyProfile"]=="B" for x in p))
            self.assertEqual(prepare_private_push_payloads(out,now=NOW+timedelta(seconds=91),allow_balanced=True),[])
            for key in BALANCED_CHECKS:
                bad=dict(out[0],checks=dict(out[0]["checks"],**{key:False}))
                self.assertEqual(prepare_private_push_payloads([bad],now=NOW,allow_balanced=True),[])
            self.assertEqual(prepare_private_push_payloads([dict(out[0],sample=True)],now=NOW,allow_balanced=True),[])
    def test_no_sector_no_signal(self):
        self.assertEqual(self.scan(Narrow(sector_fail=True),coverage_slot=0,balanced=True),[])
    def test_wide_prior_filter_preserves_original_five(self):
        rows=[dict(x) for x in DAILY["rows"]]
        for x in rows[5:12]:x["change"]=1.5
        daily={"rows":rows}
        a,_=_candidate_rows(daily,DAY,coverage_slot=0)
        b,_=_candidate_rows(daily,DAY,coverage_slot=0,balanced=True)
        self.assertEqual(b[:5],a)
        self.assertEqual(len(b),7)
        with self.assertRaises(ValueError):_candidate_rows(daily,DAY,balanced=True)
    def test_date_scoped_marker(self):
        with tempfile.TemporaryDirectory() as root:
            f=Path(root)/"marker"
            dt=NOW.replace(day=4)
            self.assertIsNone(selected_balanced_slot(dt,f))
            f.write_text(json.dumps({"schema":"balanced-v109-one-session","enabled":True,"trading_date":"2026-12-04"}))
            self.assertEqual(selected_balanced_slot(dt,f),10)
            self.assertIsNone(selected_balanced_slot(NOW,f))
            self.assertIsNone(selected_balanced_slot(dt+timedelta(days=1),f))
            self.assertIsNone(selected_balanced_slot(dt.replace(hour=14),f))
    def test_audit_shadow_to_preparation_no_actual_delivery(self):
        def audit(client,now,**kw):return audit_once(client,now=now,daily=DAILY,**kw)
        def scan(*args,**kw):return scan_real(*args,clock=lambda:NOW,**kw)
        def dispatch(result,now,allow_balanced=False):
            self.assertTrue(allow_balanced)
            p=prepare_private_push_payloads(result["verified_signals"],now=now,allow_balanced=allow_balanced)
            self.assertEqual(len(p),5)
            return {"push_ready_count":len(p),"attempted_alerts":0,"notifications_sent":0}
        with patch("v1071.audit_live.scan_real",side_effect=scan),patch("v108.shadow_loop.dispatch_from_private_audit",side_effect=dispatch):
            out=shadow.scan_summary(AffordableNarrow(),now=NOW,audit=audit,clock_source=lambda:NOW,coverage_slot=0,balanced=True)
        self.assertEqual(out["coverage_mode"],"balanced_B_trial")
        self.assertEqual(out["push_ready_count"],5)
        self.assertEqual(out["notifications_sent"],0)
        self.assertNotIn("LONG_CONDITIONS",json.dumps(out))

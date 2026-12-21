import json, tempfile, unittest
from pathlib import Path
from datetime import date,datetime,timedelta
from v109 import r12_live_diagnostics as x

DAY=date(2026,12,21)
NOW=datetime(2026,12,21,9,10,30,tzinfo=x.TW)
def row(m=7,state="completed",**kw):
    slot=datetime(2026,12,21,9,m,tzinfo=x.TW)
    return {"version":x.VERSION,"checked_at":(slot+timedelta(seconds=2)).isoformat(),
        "scan_slot":slot.isoformat(),"status":state,"qualified_count":0,"requests":32,
        "gate_counts":{"盤後初篩候選數":7,"族群方向未得到驗證":5,
            "策略未通過：VWAP同方向條件未符合":2},"push_mode":"LOCAL_PRIVATE_ENABLED",
        "attempted_alerts":0,"notifications_sent":0,"independent_pool_size":120,
        "independent_calls":1,"independent_valid":1,"independent_path_evaluations":6,
        "independent_candidates":0,**kw}

class Diagnostic(unittest.TestCase):
    def test_expected_full_and_partial(self):
        self.assertEqual(len(x.expected_slots(DAY,NOW)),3)
        self.assertEqual(len(x.expected_slots(DAY,NOW.replace(hour=14))),254)
    def test_occurrences_not_unique(self):
        r=x.summarize([row(7),row(8)],DAY,NOW)
        self.assertEqual(r["completed_slots"],2)
        self.assertEqual(r["unobserved_slots"],1)
        self.assertEqual(r["gate_counts"]["族群方向未得到驗證"],10)
        self.assertEqual(r["metrics"]["independent_valid"],2)
        self.assertFalse(r["unique_stock_coverage_verified"])
        self.assertEqual(r["independent_pool_size_max"],120)
    def test_exact_duplicates(self):
        r=x.summarize([row(),row()],DAY,NOW)
        self.assertEqual(r["completed_slots"],1)
        self.assertEqual(r["record_quality"]["identical_duplicates"],1)
    def test_conflicting_completed_excluded(self):
        r=x.summarize([row(),row(requests=33),row(8)],DAY,NOW)
        self.assertEqual(r["conflicting_completed_slots"],1)
        self.assertEqual(r["completed_slots"],1)
        self.assertEqual(r["metrics"]["requests"],32)
        self.assertTrue(r["history_integrity_review_required"])
    def test_noncompleted_not_counted_as_good(self):
        r=x.summarize([row(state="blocked_or_error"),row(8)],DAY,NOW)
        self.assertEqual(r["noncompleted_slots"],1)
        self.assertEqual(r["completed_slots"],1)
        self.assertEqual(r["metrics"]["requests"],32)
    def test_noncompleted_same_slot(self):
        r=x.summarize([row(state="already_evaluated"),row()],DAY,NOW)
        self.assertEqual(r["completed_slots"],1)
        self.assertEqual(r["noncompleted_slots"],0)
    def test_current_slot_excluded(self):
        r=x.summarize([row(10)],DAY,NOW)
        self.assertEqual(r["observed_slots"],0)
    def test_future_received_excluded(self):
        r=x.summarize([row(7,checked_at=NOW.replace(hour=10).isoformat())],DAY,NOW)
        self.assertEqual(r["completed_slots"],0)
    def test_version_filtered(self):
        r=x.summarize([row(version="V1.09.0-shadow")],DAY,NOW)
        self.assertEqual(r["record_quality"]["other_version_records"],1)
        self.assertEqual(r["completed_slots"],0)
    def test_no_missing_metrics_as_zero(self):
        a=row();del a["independent_calls"]
        r=x.summarize([a],DAY,NOW)
        self.assertNotIn("independent_calls",r["metrics"])
    def test_metric_only_int_and_nonnegative(self):
        r=x.summarize([row(requests=True,qualified_count=-1)],DAY,NOW)
        self.assertNotIn("requests",r["metrics"])
        self.assertNotIn("qualified_count",r["metrics"])
    def test_no_sensitive_fields_or_arbitrary_gate_text(self):
        r=x.summarize([row(gate_counts={"SECRET_SAMPLE_TOKEN":4},
                         status="completed",api_key="SAMPLEKEY",symbol="9999")],DAY,NOW)
        s=json.dumps(r)
        self.assertNotIn("SECRET_SAMPLE_TOKEN",s)
        self.assertNotIn("SAMPLEKEY",s)
        self.assertNotIn("9999",s)
        self.assertEqual(r["other_gate_count"],4)
    def test_provider_not_device(self):
        r=x.summarize([row(attempted_alerts=1,notifications_sent=1,qualified_count=1)],DAY,NOW)
        self.assertEqual(r["qualified_positive_slots"],1)
        self.assertEqual(r["metrics"]["notifications_sent"],1)
        self.assertFalse(r["iphone_delivery_verified"])
        self.assertFalse(r["deploy_allowed"])
    def test_missing_slot_flag(self):
        a=row();del a["scan_slot"]
        r=x.summarize([a],DAY,NOW)
        self.assertTrue(r["history_integrity_review_required"])
    def test_non_ascii_history_rotation_utf8(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            (root/x.HISTORY[0]).write_text(json.dumps(row(),ensure_ascii=False)+"\n",encoding="utf-8")
            (root/x.HISTORY[1]).write_text(json.dumps(row(),ensure_ascii=False)+"\n"+json.dumps(row(8),ensure_ascii=False)+"\ninvalid",encoding="utf-8")
            rows,info=x.load(root);r=x.summarize(rows,DAY,NOW,info)
            self.assertEqual(r["completed_slots"],2)
            self.assertEqual(info["invalid_lines"],1)
            self.assertTrue(r["history_integrity_review_required"])
            self.assertEqual(r["gate_counts"]["盤後初篩候選數"],14)
    def test_optional_previous_missing(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);(root/x.HISTORY[1]).write_text(json.dumps(row())+"\n",encoding="utf-8")
            rows,info=x.load(root);r=x.summarize(rows,DAY,NOW,info)
            self.assertEqual(info["missing_files"],1)
            self.assertFalse(r["history_integrity_review_required"])
    def test_missing_current_flag(self):
        with tempfile.TemporaryDirectory() as d:
            rows,info=x.load(Path(d));r=x.summarize(rows,DAY,NOW,info)
            self.assertTrue(r["history_integrity_review_required"])
    def test_empty_log_not_verified(self):
        r=x.summarize([],DAY,NOW)
        self.assertEqual(r["status"],"NO_USABLE_COMPLETED_SLOTS")
        self.assertFalse(r["strategy_evaluated"])
    def test_weekend_no_slots(self):
        self.assertEqual(x.expected_slots(date(2026,12,20),NOW),set())
if __name__=="__main__":unittest.main()

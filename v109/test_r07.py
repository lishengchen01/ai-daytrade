"""Gate/control tests only. No generated candles or synthetic performance."""
from dataclasses import replace
from datetime import date,timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import json

from v109 import r07_archive_gate as g
from v109.attack_defense_replay import Rules
from v109.continuation_capital_r04 import Capital

ASOF=date(2026,12,20)
# Artificial manifest metadata exclusively for validation, not actual calendar or trades.
DAYS=[date(2026,8,1)+timedelta(days=i) for i in range(110)
      if (date(2026,8,1)+timedelta(days=i)).weekday()<5][:60]
R=Rules(.025,1.5,15,.9,90,10,25)
C=Capital(100000,80000,1000,1)

class ArchiveGate(TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.m=self.root/"manifest.csv";self.p=self.root/"provenance.json"
        self.source={"source_kind":"AUTHORIZED_LOCAL_FUGLE_SCHEMA_ARCHIVE",
            "license_reference":"test only","calendar_reference":"test only",
            "eligibility_reference":"test only","cost_reference":"test only",
            "from":DAYS[0].isoformat(),"to":DAYS[-1].isoformat(),
            "trading_dates":[d.isoformat() for d in DAYS],
            "authorized_personal_backtest":True,"calendar_complete_attested":True,
            "universe_complete_attested":True,"raw_price_storage_allowed":True,"costs_confirmed":True}
        self.write()
    def write(self):
        self.p.write_text(json.dumps(self.source),encoding="utf8")
        self.m.write_text("symbol,date,exchange,instrument,known_at,long_allowed,short_allowed\n"+
            "".join(f"1101,{d},TWSE,EQUITY,{d}T08:00:00+08:00,1,1\n" for d in DAYS))
    def freeze(self,r=R):
        return g.freeze(self.m,self.p,r,C,20,20,ASOF)
    def stage(self,stage,**kw):
        return g.run_stage(stage,self.m,self.p,R,C,20,20,ASOF,**kw)
    def test_retail_cannot_cover_sixty(self):
        r=g.horizon(ASOF);self.assertEqual(r["retail_weekday_upper_bound_excluding_pilots"],16)
        self.assertFalse(r["strategy_evaluated"]);self.assertEqual(r["requests_attempted"],0)
    def test_freeze_no_prices(self):
        with patch.object(g.r06,"evaluate_stage") as read:
            r=self.stage("freeze")
        read.assert_not_called();self.assertEqual(r["split_days"],[20,20,20])
        self.assertEqual(r["split_stock_days"],[20,20,20]);self.assertFalse(r["deploy_allowed"])
    def test_cost_input_nonzero(self):
        with self.assertRaises(ValueError):self.freeze(replace(R,entry_bps=0))
    def test_license_storage_required(self):
        for key in ("authorized_personal_backtest","raw_price_storage_allowed","costs_confirmed",
                    "universe_complete_attested","calendar_complete_attested"):
            self.source[key]=False;self.write()
            with self.assertRaises(ValueError):self.freeze()
            self.source[key]=True
    def test_manifest_entire_missing_date(self):
        self.m.write_text("\n".join(self.m.read_text().splitlines()[:-1]))
        with self.assertRaises(ValueError):self.freeze()
    def test_calendar_not_price_selected(self):
        self.source["trading_dates"][-1]="2026-12-18";self.source["to"]="2026-12-18";self.write()
        with self.assertRaises(ValueError):self.freeze()
    def test_digest_covers_cost_and_provenance(self):
        first=self.freeze()[0]
        self.assertNotEqual(first,self.freeze(replace(R,entry_bps=11))[0])
        self.source["cost_reference"]="different receipt";self.write()
        self.assertNotEqual(first,self.freeze()[0])
    def test_final_receipt_before_access(self):
        plan=self.freeze()[0]
        with patch.object(g.r06,"evaluate_stage") as read:
            with self.assertRaises(ValueError):self.stage("final",confirmed=True,plan_sha=plan,directory=self.root)
            with self.assertRaises(ValueError):self.stage("screen",confirmed=True,plan_sha="bad",directory=self.root)
        read.assert_not_called()
    def test_missing_market_files_no_performance(self):
        plan=self.freeze()[0]
        with patch.object(g.r06.previous,"block") as eval:
            r=self.stage("screen",confirmed=True,plan_sha=plan,directory=self.root)
        eval.assert_not_called()
        self.assertEqual(r["status"],"BLOCKED_COVERAGE");self.assertFalse(r["strategy_evaluated"])
        self.assertEqual(set(r["blocks"]),{"discovery","holdout"})

if __name__=="__main__":
    import unittest;unittest.main()

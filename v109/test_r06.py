"""R06 guard and schema tests only, not artificial strategy performance."""
from datetime import date,datetime,timedelta
from contextlib import contextmanager
from unittest.mock import patch
import unittest
from v109 import r06_gap_audit as a,r06_private_pilot as p,r06_validation as v
from v109.r05_quality_probe import Blocked

D=date(2026,12,14);S="2303"
NOW=lambda:datetime(2026,12,19,10,tzinfo=a.TW)

def payload(day=D,sym=S,exclude=()):
    start=datetime.combine(day,a.START,a.TW)
    return dict(symbol=sym,exchange="TWSE",sort="asc",timeframe="1",
                data=[dict(date=(start+timedelta(minutes=i)).isoformat(),
                           open=10,high=10,low=10,close=10,volume=1)
                      for i in range(a.N) if i not in exclude])

def evidence(no_trade=(),unknown=(),day=D,sym=S):
    start=datetime.combine(day,a.START,a.TW)
    return dict(symbol=sym,date=day.isoformat(),exchange="TWSE",
                scope="regular_board_lot_0900_1319",independent_source_attested=True,
                complete_coverage_attested=True,authorized_personal_use=True,
                minute_status={(start+timedelta(minutes=i)).strftime("%H:%M"):
                  "NO_TRADE" if i in no_trade else "UNKNOWN" if i in unknown else "TRADED"
                  for i in range(a.N)})

@contextmanager
def free():yield

@contextmanager
def busy():raise Blocked("SCANNER_BUSY");yield

class Gap(unittest.TestCase):
    def test_dense(self):
        self.assertTrue(a.audit(payload(),S,D)["dense_eligible"])
    def test_absent_five_not_provider_fault(self):
        r=a.audit(payload(exclude=[0,1,5,6,259]),S,D)
        self.assertEqual([r[k] for k in ("observed","missing","leading_missing","interior_missing","trailing_missing","missing_runs","longest_missing_run")],[255,5,2,2,1,3,2])
        self.assertEqual(r["gap_reasons"],{"unresolved":5});self.assertFalse(r["dense_eligible"])
    def test_attested_no_trade_still_sparse(self):
        q=a.audit(payload(exclude=[5]),S,D,evidence=evidence([5]))
        self.assertEqual(q["gap_reasons"],{"reported_no_trade":1})
        self.assertFalse(q["dense_eligible"]);self.assertFalse(q["independent_evidence_verified"])
    def test_missing_trade_conflict(self):
        q=a.audit(payload(exclude=[5]),S,D,evidence=evidence())
        self.assertEqual(q["status"],"CROSS_SOURCE_CONFLICT")
    def test_observed_contradicts_no_trade(self):
        self.assertEqual(a.audit(payload(),S,D,evidence=evidence([5]))["observed_vs_no_trade_conflicts"],1)
    def test_disallowed_evidence_scope(self):
        e=evidence();e["scope"]="daily_volume"
        self.assertEqual(a.audit(payload(),S,D,evidence=e)["status"],"INVALID_ROWS_OR_EVIDENCE")
    def test_all_missing(self):
        q=a.audit(payload(exclude=range(260)),S,D)
        self.assertEqual((q["leading_missing"],q["trailing_missing"],q["interior_missing"]),(260,0,0))
    def test_zero_volume_no_synthetic_bar(self):
        d=payload();d["data"][0]["volume"]=0
        q=a.audit(d,S,D);self.assertFalse(q["dense_eligible"])
        self.assertEqual(q["invalid"]["ohlcv"],1)
    def test_duplicate_invalid(self):
        d=payload();d["data"].insert(1,d["data"][0])
        self.assertEqual(a.audit(d,S,D)["invalid"]["duplicate"],1)
    def test_auction_excluded_from_expected(self):
        d=payload();extra=dict(d["data"][-1]);extra["date"]="2026-12-14T13:30:00+08:00";d["data"].append(extra)
        self.assertTrue(a.audit(d,S,D)["dense_eligible"])
    def test_invalid_metadata_not_missing(self):
        d=payload();d["symbol"]="1101"
        self.assertIsNone(a.audit(d,S,D)["missing"])

class Pilot(unittest.TestCase):
    def opts(self):
        return dict(now=NOW,guard=free,present=lambda:True,key_reader=lambda:"TEST",
                    request=lambda s,d,k:payload(d,s),sleep=lambda n:None)
    def test_new_symbols_days(self):
        self.assertEqual(len(a.PILOT),8)
        self.assertTrue(all(s not in ("1101","1216") and d!=date(2026,12,18) for s,d in a.PILOT))
    def test_bound_and_no_raw(self):
        q=p.run(True,True,**self.opts())
        self.assertEqual((q["requests_attempted"],q["observed_minutes"]),(8,2080))
        self.assertFalse(q["raw_saved"]);self.assertFalse(q["strategy_evaluated"])
    def test_no_confirm_no_request(self):
        q=p.run(True,False,**self.opts());self.assertEqual(q["requests_attempted"],0)
    def test_busy_stops_before_key(self):
        k=self.opts();k["guard"]=busy;k["key_reader"]=lambda:self.fail("unexpected key")
        self.assertEqual(p.run(True,True,**k)["reason"],"SCANNER_BUSY")
    def test_transport_stop_not_no_trade(self):
        k=self.opts()
        def request(*args):raise Blocked("HTTP_429")
        k["request"]=request
        q=p.run(True,True,**k)
        self.assertEqual((q["requests_attempted"],q["unclassified_minutes"],q["absent_minutes"]),(1,2080,0))

class Gate(unittest.TestCase):
    def test_screen_all_blocks_quality_before_performance(self):
        with patch.object(v,"load_block",side_effect=[([1],{"complete":True}),([],{"complete":False})]) as load:
            with patch.object(v.previous,"block",side_effect=AssertionError("performance must wait")):
                q=v.evaluate_stage("screen","plan",{},([1],[2],[3]),".",None,None)
        self.assertEqual(q["status"],"BLOCKED_COVERAGE")
        self.assertEqual([x.args[1] for x in load.call_args_list],[{1},{2}])
    def test_final_rejects_other_policy(self):
        with patch.object(v,"load_block",side_effect=AssertionError("final must not open")):
            with self.assertRaises(ValueError):
                v.evaluate_stage("final","p",{},([1],[2],[3]),".",None,None,{"policy":"R05"})
    def test_pilot_dates_refused(self):
        with patch.object(v.previous,"freeze",return_value=("x",{("2303",D):None},([],[],[]),[])):
            with self.assertRaises(ValueError):v.freeze("x",None,None,20,20)

if __name__=="__main__":unittest.main()

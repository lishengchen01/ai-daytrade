from unittest import TestCase
from unittest.mock import patch
from dataclasses import replace
from datetime import datetime, timedelta
from contextlib import nullcontext
from types import SimpleNamespace
from v109 import r10_memory_replay as x
from v109 import r05_quality_probe as q

def report(day):
    return {"stat":"OK","date":day.strftime("%Y%m%d"),"tables":[
        {"fields":["證券代號","證券名稱","暫停現股賣出後 現款買進當沖註記","成交股數"],
         "data":[[s,"name","Y" if s=="1216" else "",999] for s in x.SYMBOLS]}]}

class Quality(TestCase):
    def test_fixed_plan(self):
        self.assertEqual([len(g) for g in x.GROUPS],[20]*3)
        self.assertEqual(x.plan()["stock_days"],240)
        self.assertEqual(x.plan()["max_fugle_requests"],12)
    def test_read_only_status_and_no_timestamp_invention(self):
        y=x.eligibility_report(report(x.h.DAYS[0]),x.h.DAYS[0])
        self.assertTrue(y["1101"].short_allowed)
        self.assertFalse(y["1216"].short_allowed)
        self.assertIsNone(y["1101"].known_at)
    def test_date_mismatch(self):
        with self.assertRaises(q.Blocked):x.eligibility_report(report(x.h.DAYS[0]),x.h.DAYS[1])
    def test_unknown_flag(self):
        y=report(x.h.DAYS[0]);y["tables"][0]["data"][0][2]="?"
        with self.assertRaises(q.Blocked):x.eligibility_report(y,x.h.DAYS[0])
    def test_missing_fixed_member(self):
        y=report(x.h.DAYS[0]);y["tables"][0]["data"].pop()
        with self.assertRaises(q.Blocked):x.eligibility_report(y,x.h.DAYS[0])
    def test_ignore_volume(self):
        y=report(x.h.DAYS[0]);y["tables"][0]["data"][0][3]="not numeric"
        self.assertTrue(x.eligibility_report(y,x.h.DAYS[0])["1101"].long_allowed)
    def test_missing_day_preserved(self):
        day=x.GROUPS[0][0]
        p={"symbol":"1101","exchange":"TWSE","timeframe":"1","sort":"asc","data":[]}
        y=x.split_range(p,"1101",x.GROUPS[0])
        self.assertEqual(len(y),20);self.assertEqual(y[day]["data"],[])
    def test_no_other_dates(self):
        p={"symbol":"1101","exchange":"TWSE","timeframe":"1","sort":"asc",
           "data":[{"date":"2026-07-01T09:00:00+08:00"}]}
        with self.assertRaises(q.Blocked):x.split_range(p,"1101",x.GROUPS[0])
    def test_wrong_order(self):
        d=x.GROUPS[0][0].isoformat()
        p={"symbol":"1101","exchange":"TWSE","timeframe":"1","sort":"asc",
           "data":[{"date":d+"T09:01:00+08:00"},{"date":d+"T09:00:00+08:00"}]}
        with self.assertRaises(q.Blocked):x.split_range(p,"1101",x.GROUPS[0])
    def test_no_raw_storage_permission_claim(self):
        self.assertFalse(x.SAFE["preopen_eligibility_verified"])
        self.assertFalse(x.SAFE["costs_confirmed"])

class Workflow(TestCase):
    def run_case(self,*,complete=True,passed=False,public=report,confirmed=True):
        state=["Running"];actions=[];dates_read=[]
        now=lambda:datetime(2026,12,20,14,tzinfo=x.TW)
        def task(action):
            actions.append(action)
            if action=="stop":state[0]="Ready"
            if action=="start":state[0]="Running"
            return state[0]
        def collect(dates,expected,key,out,*args):
            dates_read.append(dates)
            return [],{"complete":complete,"usable_stock_days":80 if complete else 79,
                       "expected_stock_days":80}
        with patch.object(x,"collect",side_effect=collect),patch.object(x,"summarize_block",return_value={"pass":passed}) as evaluate:
            result=x.run(confirmed,public=public,task=task,beat=lambda:("V1.09.1-shadow",now()),
              now=now,sleep=lambda _:None,guard=lambda **kw:nullcontext(),
              keyreader=lambda:"mock",keypresent=lambda:True)
        return result,actions,dates_read,evaluate.call_count
    def test_no_consent_no_actions(self):
        y,actions,ds,n=self.run_case(confirmed=False)
        self.assertEqual(actions,[]);self.assertEqual(ds,[]);self.assertEqual(n,0)
    def test_public_failure_no_pause_or_key(self):
        y,actions,ds,n=self.run_case(public=lambda _: {})
        self.assertEqual(actions,[]);self.assertFalse(y["strategy_evaluated"])
    def test_missing_data_no_evaluation_final_unopened(self):
        y,actions,ds,n=self.run_case(complete=False)
        self.assertEqual(ds,list(x.GROUPS[:2]));self.assertEqual(n,0)
        self.assertEqual(y["scanner_restore"],"RUNNING_VERSION_HEARTBEAT_VERIFIED")
    def test_failed_screen_blocks_final(self):
        y,actions,ds,n=self.run_case()
        self.assertEqual(ds,list(x.GROUPS[:2]));self.assertEqual(n,2)
        self.assertTrue(y["strategy_evaluated"]);self.assertFalse(y["deploy_allowed"])
        self.assertIn("start",actions)
    def test_pass_final_once_no_deploy(self):
        y,actions,ds,n=self.run_case(passed=True)
        self.assertEqual(ds,list(x.GROUPS));self.assertEqual(n,3)
        self.assertFalse(y["deploy_allowed"]);self.assertFalse(y["costs_confirmed"])
        self.assertIn("start",actions)

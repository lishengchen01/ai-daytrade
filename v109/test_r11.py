from unittest import TestCase
from contextlib import nullcontext
from datetime import datetime,timedelta
from decimal import Decimal as D
from v109 import r11_sparse_quality as x

def bar(v=1):return tuple(D(str(i)) for i in (10,11,9,10,v))
def dense():
    return {i:bar() for i in range(x.N)}, {i:bar(5) for i in range(0,x.N,5)}

class Audit(TestCase):
    def test_dense(self):
        a,b=dense();c,w,p=x.summarize_pair(a,b)
        self.assertEqual(c["OBSERVED"],260)
        self.assertEqual(w["MATCH"],52)
        for k in p:self.assertEqual(p[k]["dense_path_available"],len(x.SLOTS))
    def test_sparse_match_is_only_candidate(self):
        a,b=dense();del a[30];b[30]=bar(4)
        c,w,p=x.summarize_pair(a,b)
        self.assertEqual(c["NO_TRADE_CANDIDATE"],1)
        self.assertEqual(c["absent_raw"],1)
        self.assertFalse(x.SAFE["independent_evidence_verified"])
        self.assertLess(p["clock"]["dense_path_available"],len(x.SLOTS))
    def test_volume_conflict(self):
        a,b=dense();del a[30]
        c,w,p=x.summarize_pair(a,b)
        self.assertEqual(c["CONFLICT"],5)
        self.assertEqual(w["CONFLICT"],1)
    def test_price_conflict(self):
        a,b=dense();b[30]=(D(10),D(12),D(9),D(10),D(5))
        self.assertEqual(x.summarize_pair(a,b)[0]["CONFLICT"],5)
    def test_missing_windows(self):
        a,b=dense();del b[30]
        self.assertEqual(x.audit_day(a,b)[0][30],"CONFLICT")
        for i in range(30,35):del a[i]
        self.assertEqual(x.audit_day(a,b)[0][30],"UNRESOLVED")
    def test_five_only(self):
        a,b=dense()
        for i in range(30,35):del a[i]
        self.assertEqual(x.audit_day(a,b)[0][30],"CONFLICT")
    def test_all_absent_kept(self):
        c,w,p=x.summarize_pair({}, {})
        self.assertEqual(c["UNRESOLVED"],260)
        self.assertEqual(w["BOTH_ABSENT"],52)
        for k in p:self.assertEqual(sum(p[k].values()),len(x.SLOTS))
    def test_no_horizon_survivor_selection(self):
        a,b=dense();del a[26];b[25]=bar(4)
        c,w,p=x.summarize_pair(a,b)
        self.assertEqual(p["clock"]["next_minute_unverified"],1)
        for k in p:self.assertEqual(sum(p[k].values()),len(x.SLOTS))
    def test_ohlcv_order(self):
        a={0:(D(9),D(12),D(9),D(11),D(1)),4:(D(11),D(13),D(10),D(12),D(2))}
        b={0:(D(9),D(13),D(9),D(12),D(3))}
        self.assertEqual(x.audit_day(a,b)[0][1],"NO_TRADE_CANDIDATE")
    def test_frame_and_date_checks(self):
        d=x.GROUPS[0][0]
        p={"symbol":"1101","exchange":"TWSE","timeframe":"5","sort":"asc","data":[]}
        self.assertEqual(len(x.split(p,"1101",x.GROUPS[0],5)),20)
        self.assertRaises(x.q.Blocked,x.split,p,"1101",x.GROUPS[0],1)
        p["data"]=[dict(date=d.isoformat()+"T09:01:00+08:00",open=10,high=11,low=9,close=10,volume=1)]
        self.assertRaises(x.q.Blocked,x.split,p,"1101",x.GROUPS[0],5)
    def test_duplicate_and_outside_session(self):
        d=x.GROUPS[0][0]
        b=dict(date=d.isoformat()+"T09:00:00+08:00",open=10,high=11,low=9,close=10,volume=1)
        p={"symbol":"1101","exchange":"TWSE","timeframe":"1","sort":"asc","data":[b,b]}
        self.assertRaises(x.q.Blocked,x.split,p,"1101",x.GROUPS[0],1)
        p["data"]=[{**b,"date":d.isoformat()+"T13:26:00+08:00"}]
        self.assertRaises(x.q.Blocked,x.split,p,"1101",x.GROUPS[0],1)
    def test_zero_bad_adjusted(self):
        d=x.GROUPS[0][0]
        p={"symbol":"1101","exchange":"TWSE","timeframe":"1","sort":"asc","data":[dict(date=d.isoformat()+"T09:00:00+08:00",open=10,high=11,low=9,close=10,volume=0)]}
        self.assertRaises(x.q.Blocked,x.split,p,"1101",x.GROUPS[0],1)
        p["data"]=[];p["adjusted"]=True
        self.assertRaises(x.q.Blocked,x.split,p,"1101",x.GROUPS[0],1)

class Workflow(TestCase):
    def case(self,confirmed=True,fail=False,restore_ok=True):
        state=["Running"];calls=[];actions=[]
        now=lambda:datetime(2026,12,20,14,tzinfo=x.TW)
        def task(action):
            actions.append(action)
            if action=="stop":state[0]="Ready"
            if action=="start" and restore_ok:state[0]="Running"
            return state[0]
        def request(sym,dates,frame,key):
            calls.append((sym,dates,frame))
            if fail:raise x.q.Blocked("HTTP_429")
            return {"symbol":sym,"exchange":"TWSE","timeframe":str(frame),"sort":"asc","data":[]}
        out=x.run(confirmed,request=request,now=now,task=task,beat=lambda:("V1.09.1-shadow",now()),
            sleep=lambda _:None,guard=lambda **kw:nullcontext(),keypresent=lambda:True,keyreader=lambda:"mock")
        return out,calls,actions
    def test_plan_and_no_final(self):
        out,calls,actions=self.case()
        self.assertEqual(out["fugle_requests"],16)
        self.assertEqual(set(c[1] for c in calls),set(x.GROUPS))
        self.assertNotIn(x.r10.GROUPS[2],set(c[1] for c in calls))
        self.assertEqual(out["scanner_restore"],"RUNNING_VERSION_HEARTBEAT_VERIFIED")
        self.assertFalse(out["strategy_evaluated"])
        self.assertFalse(out["deploy_allowed"])
        self.assertEqual(out["blocks"]["discovery"]["coverage"]["UNRESOLVED"],20800)
        self.assertEqual(out["blocks"]["holdout"]["opportunities_each_method"],80*len(x.SLOTS))
    def test_no_consent(self):
        out,calls,actions=self.case(confirmed=False)
        self.assertFalse(calls);self.assertFalse(actions)
    def test_restore_on_failure(self):
        out,calls,actions=self.case(fail=True)
        self.assertEqual(out["fugle_requests"],1)
        self.assertEqual(out["reason"],"HTTP_429")
        self.assertIn("start",actions)
        self.assertEqual(out["scanner_restore"],"RUNNING_VERSION_HEARTBEAT_VERIFIED")
    def test_restore_failure_visible(self):
        out,_,_=self.case(restore_ok=False)
        self.assertEqual(out["status"],"RESTORE_REVIEW_REQUIRED")
    def test_unplanned_final_rejected_before_transport(self):
        self.assertRaises(x.q.Blocked,x.fetch_range,"1101",x.r10.GROUPS[2],1,"mock")

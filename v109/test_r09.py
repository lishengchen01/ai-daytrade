"""Engineering-only fixtures. No price-performance simulation or real API."""
import unittest
from contextlib import nullcontext, contextmanager
from datetime import datetime,timedelta
from unittest.mock import Mock
from v109 import r09_history_depth as r
from v109 import r05_quality_probe as q

NOW=datetime(2026,12,20,22,30,tzinfo=r.TW)
def response(day):
    stamp=datetime.combine(day,datetime.min.time(),r.TW)+timedelta(hours=9)
    return {"symbol":r.SYMBOL,"exchange":"TWSE","type":"EQUITY","timeframe":"1","sort":"asc",
            "data":[{"date":stamp.isoformat(),"open":10,"high":10,"low":10,"close":10,"volume":1}]}
def run(request,**kw):
    return r.probe(True,now=kw.pop("now",lambda:NOW),guard=kw.pop("guard",nullcontext),
                  present=lambda:True,key_reader=lambda:"test-only",request=request,sleep=lambda _:None,**kw)

class Tests(unittest.TestCase):
    def test_calendar(self):
        v=r.calendar()
        self.assertEqual(v["official_date_count"],60)
        self.assertEqual([x["dates"] for x in v["blocks"]],[20,20,20])
        self.assertNotIn(r.OLD,r.DAYS);self.assertNotIn(r.ANCHOR,r.DAYS)
        self.assertFalse(v["minute_archive_complete"])
    def test_access_sparse_is_not_performance(self):
        v=run(lambda d,k:response(d))
        self.assertEqual(v["status"],"OLD_DATE_ACCESS_CONFIRMED_NOT_ARCHIVE")
        self.assertTrue(v["old_date_access_verified"]);self.assertEqual(v["requests_attempted"],2)
        self.assertFalse(v["results"]["old"]["dense"]);self.assertFalse(v["strategy_evaluated"])
        self.assertFalse(v["deploy_allowed"]);self.assertFalse(v["raw_saved"])
    def test_ignored_from_parameter(self):
        v=run(lambda d,k:response(r.ANCHOR))
        self.assertEqual(v["status"],"OLD_DATE_NOT_CONFIRMED_RECENT_OK")
        self.assertFalse(v["old_date_access_verified"])
    def test_404_old_recent_ok(self):
        def req(d,k):
            if d==r.OLD:raise q.Blocked("HTTP_404")
            return response(d)
        v=run(req)
        self.assertEqual(v["status"],"OLD_DATE_NOT_CONFIRMED_RECENT_OK")
        self.assertEqual(v["requests_attempted"],2)
    def test_no_retry_throttle(self):
        f=Mock(side_effect=q.Blocked("HTTP_429"))
        v=run(f)
        self.assertEqual(v["reason"],"HTTP_429");self.assertEqual(f.call_count,1)
    def test_no_retry_auth(self):
        f=Mock(side_effect=q.Blocked("HTTP_401"));v=run(f)
        self.assertEqual(v["reason"],"HTTP_401");self.assertEqual(f.call_count,1)
    def test_no_consent_no_key(self):
        k=Mock();v=r.probe(False,key_reader=k)
        k.assert_not_called();self.assertEqual(v["requests_attempted"],0)
    def test_market_window(self):
        f=Mock();v=run(f,now=lambda:datetime(2026,12,21,9,tzinfo=r.TW))
        f.assert_not_called();self.assertEqual(v["reason"],"OUTSIDE_ALLOWED_WINDOW")
    def test_no_preopen_pause(self):
        t=Mock();v=r.pause_and_probe(True,task=t,now=lambda:datetime(2026,12,21,8,tzinfo=r.TW))
        t.assert_not_called();self.assertEqual(v["scanner_restore"],"NOT_TOUCHED")
    def test_restore_after_probe_error(self):
        states=["Running","Ready","Ready","Running"]
        cmds=[]
        def task(a):
            cmds.append(a)
            if a=="state":return states.pop(0)
        v=r.pause_and_probe(True,now=lambda:NOW,task=task,run=Mock(side_effect=ValueError()),
                           beat=lambda:("V1.09.1-shadow",NOW),sleep=lambda _:None)
        self.assertEqual(v["scanner_restore"],"RUNNING_VERSION_HEARTBEAT_VERIFIED")
        self.assertEqual(cmds,["state","stop","state","state","start","state"])
    def test_restore_stale_not_verified(self):
        v=r.restore(NOW,task=lambda a:"Running",beat=lambda:("V1.09.1-shadow",NOW-timedelta(minutes=1)),sleep=lambda _:None)
        self.assertEqual(v,"RESTORE_NOT_VERIFIED")
    def test_initial_unknown_never_stop(self):
        t=Mock(return_value="Ready")
        v=r.pause_and_probe(True,task=t,now=lambda:NOW,beat=lambda:("V1.09.1-shadow",NOW))
        self.assertEqual(v["scanner_restore"],"NOT_TOUCHED")
        t.assert_called_once_with("state")
    def test_error_stop_still_restore(self):
        cmds=[]
        def task(a):
            cmds.append(a)
            if a=="stop":raise q.Blocked("STOP")
            return "Running"
        v=r.pause_and_probe(True,now=lambda:NOW,task=task,beat=lambda:("V1.09.1-shadow",NOW),sleep=lambda _:None)
        self.assertIn("state",cmds[2:]);self.assertEqual(v["reason"],"STOP_OR_PROBE_FAILED")
    def test_no_consent_never_stop(self):
        t=Mock()
        v=r.pause_and_probe(False,task=t)
        t.assert_not_called();self.assertEqual(v["scanner_restore"],"NOT_TOUCHED")
    def test_wait_retries_busy_then_holds_lock(self):
        attempts=[];held=[];sleeps=[]
        @contextmanager
        def guard():
            attempts.append(1)
            if len(attempts)<3:raise q.Blocked("SCANNER_BUSY")
            held.append(True)
            try:yield
            finally:held.pop()
        with r.wait_for_scanner_guard(task=lambda a:"Ready",guard=guard,
                                      now=lambda:NOW,sleep=sleeps.append,monotonic=lambda:0):
            self.assertTrue(held)
        self.assertFalse(held);self.assertEqual(len(attempts),3)
        self.assertEqual(sleeps,[3.,3.])
    def test_busy_timeout_no_api(self):
        f=Mock()
        @contextmanager
        def guard():
            raise q.Blocked("SCANNER_BUSY")
            yield
        v=run(f,guard=lambda:r.wait_for_scanner_guard(task=lambda a:"Ready",guard=guard,
                            now=lambda:NOW,sleep=lambda _:None,monotonic=lambda:0))
        self.assertEqual(v["reason"],"SCANNER_LOCK_TIMEOUT")
        f.assert_not_called();self.assertEqual(v["requests_attempted"],0)
    def test_auto_restart_blocks_before_guard(self):
        g=Mock()
        with self.assertRaisesRegex(q.Blocked,"SCANNER_TASK_NOT_READY"):
            with r.wait_for_scanner_guard(task=lambda a:"Running",guard=g,now=lambda:NOW):
                self.fail("unexpected guard")
        g.assert_not_called()
    def test_auto_restart_during_guard_releases(self):
        states=iter(["Ready","Running"]);released=[]
        @contextmanager
        def guard():
            try:yield
            finally:released.append(True)
        with self.assertRaisesRegex(q.Blocked,"SCANNER_TASK_NOT_READY"):
            with r.wait_for_scanner_guard(task=lambda a:next(states),guard=guard,now=lambda:NOW):
                self.fail("unexpected guard")
        self.assertTrue(released)
    def test_no_retry_when_error_from_inside_body(self):
        g=Mock(side_effect=lambda:nullcontext())
        with self.assertRaisesRegex(q.Blocked,"SCANNER_BUSY"):
            with r.wait_for_scanner_guard(task=lambda a:"Ready",guard=g,now=lambda:NOW):
                raise q.Blocked("SCANNER_BUSY")
        self.assertEqual(g.call_count,1)
    def test_state_change_during_cooldown_reports_zero_requests(self):
        f=Mock();v=run(f,pre_request=lambda:r.require_stopped(lambda a:"Running"))
        self.assertEqual(v["reason"],"SCANNER_TASK_NOT_READY")
        self.assertEqual(v["requests_attempted"],0);f.assert_not_called()
    def test_state_change_stops_second_request(self):
        f=Mock(side_effect=lambda d,k:response(d))
        checks=iter(["Ready","Running"])
        v=run(f,pre_request=lambda:r.require_stopped(lambda a:next(checks)))
        self.assertEqual(v["requests_attempted"],1)
        self.assertEqual(f.call_count,1);self.assertEqual(v["reason"],"SCANNER_TASK_NOT_READY")
    def test_restore_invalid_version(self):
        v=r.restore(NOW,task=lambda a:"Running",beat=lambda:("V1.09.0-shadow",NOW),sleep=lambda _:None)
        self.assertEqual(v,"RESTORE_NOT_VERIFIED")

if __name__=="__main__":unittest.main()

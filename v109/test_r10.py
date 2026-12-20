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

class PublicTransport(TestCase):
    def runner(self, responses):
        calls=[]
        def run(args,**kwargs):
            calls.append((args,kwargs))
            result=responses.pop(0)
            if isinstance(result,Exception):raise result
            return result
        return run,calls
    @staticmethod
    def done(stdout=b"",code=0):
        return SimpleNamespace(stdout=stdout,returncode=code)
    def check_blocked(self,responses,reason,day=None,platform="win32",calls_expected=None):
        run,calls=self.runner(responses)
        with self.assertRaisesRegex(q.Blocked,reason):
            x.public_curl(day or x.h.DAYS[0],runner=run,platform=platform)
        if calls_expected is not None:self.assertEqual(len(calls),calls_expected)
    def test_schannel_success_fixed_url_no_insecure_flags_does_not_send_key(self):
        payload=report(x.h.DAYS[0])
        body=x.json.dumps(payload).encode()+b"\n200"
        run,calls=self.runner([self.done(b"curl 8.8.0 libcurl/8.8.0 Schannel\n"),self.done(body)])
        y=x.public_curl(x.h.DAYS[0],runner=run,platform="win32")
        self.assertEqual(len(x.eligibility_report(y,x.h.DAYS[0])),4)
        self.assertEqual(len(calls),2)
        args,kw=calls[1]
        self.assertTrue(args[0].endswith("curl.exe"))
        self.assertEqual(args[1],"-q")
        self.assertEqual(args[-1],x.TWSE+"?response=json&date=20260901&selectType=All")
        for flag in ("--insecure","-k","--ssl-no-revoke","--location","-L","--header","--proxy-insecure"):
            self.assertNotIn(flag,args)
        self.assertIn("=https",args)
        self.assertEqual(args[args.index("--noproxy")+1],"*")
        self.assertFalse(kw.get("shell",False))
    def test_unplanned_date_never_starts_curl(self):
        self.check_blocked([],"UNPLANNED_DATE",day=x.h.DAYS[0]-timedelta(days=1),calls_expected=0)
    def test_other_platform_no_network(self):
        self.check_blocked([],"TWSE_WINDOWS_SCHANNEL_REQUIRED",platform="linux",calls_expected=0)
    def test_alternate_tls_backend_no_http(self):
        self.check_blocked([self.done(b"curl 8 libcurl/8 OpenSSL\n")],"TWSE_SCHANNEL_BACKEND_UNVERIFIED",calls_expected=1)
    def test_native_tls_failure_stops_without_fallback(self):
        self.check_blocked([self.done(b"curl 8 Schannel\n"),self.done(code=60)],"TWSE_CURL_EXIT_60",calls_expected=2)
    def test_redirect_not_followed(self):
        self.check_blocked([self.done(b"curl 8 Schannel\n"),self.done(b"{}\n302")],"TWSE_HTTP_NOT_200",calls_expected=2)
    def test_non_json_stops(self):
        self.check_blocked([self.done(b"curl 8 Schannel\n"),self.done(b"<html>\n200")],"TWSE_JSON_INVALID",calls_expected=2)
    def test_too_large_rejected(self):
        self.check_blocked([self.done(b"curl 8 Schannel\n"),self.done(b"x"*(x.MAX_BYTES+1)+b"\n200")],"TWSE_RESPONSE_TOO_LARGE",calls_expected=2)
    def test_timeout_and_missing_binary_stops(self):
        self.check_blocked([x.subprocess.TimeoutExpired("curl.exe",8)],"TWSE_CURL_TIMEOUT",calls_expected=1)
        self.check_blocked([FileNotFoundError()],"TWSE_SYSTEM_CURL_NOT_FOUND",calls_expected=1)
    def test_private_fetch_never_uses_public_curl(self):
        with patch.object(x,"get_json",return_value={"ok":True}) as private,patch.object(x,"public_curl") as public:
            x.fetch_range(x.SYMBOLS[0],x.GROUPS[0],"mock-key")
        public.assert_not_called()
        self.assertEqual(private.call_args.args[1]["X-API-KEY"],"mock-key")

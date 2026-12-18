"""R03 provider-shaped fixtures only; never real price data."""
from datetime import date,datetime,time,timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from dataclasses import replace
import csv,json,unittest

from v109.attack_defense_replay import Bar,Session,TW,N_BARS
from v109.test_cost_regime_replay import R, fixtures
from v109.point_in_time_regime import (
    Eligibility,InputDay,read_manifest,parse_fugle_day,load_local,
    regime,decision,build_sessions,report,ROUTES
)

def eligible(day=date(2025,1,6),long=True,short=True):
    return Eligibility("1234",day,"TWSE",datetime.combine(day,time(8),TW),long,short)

def payload(e):
    start=datetime.combine(e.day,time(9),TW)
    return {"symbol":e.symbol,"exchange":e.exchange,"type":"EQUITY","timeframe":"1","sort":"asc",
            "data":[{"date":(start+timedelta(minutes=i)).isoformat(),
                     "open":50,"high":50.1,"low":49.9,"close":50,"volume":2}
                    for i in range(N_BARS)]}

def manifest(path,e):
    with path.open("w",newline="") as f:
        w=csv.writer(f);w.writerow(("symbol","date","exchange","instrument","known_at","long_allowed","short_allowed"))
        w.writerow((e.symbol,e.day.isoformat(),e.exchange,"EQUITY",e.known_at.isoformat(),
                    int(e.long_allowed),int(e.short_allowed)))

def trending(e,d=1):
    start=datetime.combine(e.day,time(9),TW)
    return Session(tuple(Bar(start+timedelta(minutes=i),50+d*i*.005,
                             50+d*i*.005+.02,50+d*i*.005-.02,50+d*i*.005,1000)
                         for i in range(N_BARS)),())

class R03(unittest.TestCase):
    def test_provider_volume_units_and_window(self):
        e=eligible();p=payload(e)
        p["data"].append({**p["data"][-1],"date":datetime.combine(e.day,time(13,30),TW).isoformat()})
        s=parse_fugle_day(p,e)
        self.assertEqual(len(s.session.bars),260);self.assertEqual(s.session.bars[0].volume,2000)
    def test_missing_minutes_not_synthesized(self):
        e=eligible();p=payload(e);p["data"].pop(50)
        with self.assertRaises(ValueError):parse_fugle_day(p,e)
    def test_metadata_duplicates_wrong_day_and_auction_rejected(self):
        e=eligible()
        for bad in ({**payload(e),"timeframe":"5"},{**payload(e),"symbol":"5678"},
                    {**payload(e),"sample":True},{**payload(e),"exchange":"TPEX"}):
            with self.assertRaises(ValueError):parse_fugle_day(bad,e)
        p=payload(e);p["data"].insert(1,p["data"][0])
        with self.assertRaises(ValueError):parse_fugle_day(p,e)
        p=payload(e);p["data"].append({**p["data"][-1],"date":datetime.combine(e.day,time(13,26),TW).isoformat()})
        with self.assertRaises(ValueError):parse_fugle_day(p,e)
    def test_manifest_point_in_time_and_coverage(self):
        e=eligible()
        with TemporaryDirectory() as tmp:
            root=Path(tmp);m=root/"manifest.csv";manifest(m,e)
            self.assertEqual(read_manifest(m),{(e.symbol,e.day):e})
            ds,q=load_local(m,root)
            self.assertFalse(q["complete_coverage"]);self.assertEqual(q["exclusions"],{"missing_file":1})
            self.assertEqual(report(ds,R,holdout=1,final_days=1,source="authorized_local_unverified",coverage=q)["status"],
                             "BLOCKED_INCOMPLETE_COVERAGE")
            (root/(e.symbol+"_"+e.day.isoformat()+".json")).write_text(json.dumps(payload(e)))
            ds,q=load_local(m,root)
            self.assertTrue(q["complete_coverage"]);self.assertEqual(len(ds),1)
            manifest(m,replace(e,known_at=datetime.combine(e.day,time(10),TW)))
            with self.assertRaises(ValueError):read_manifest(m)
    def test_reject_fund_symbol_and_unexpected_future_status(self):
        with TemporaryDirectory() as tmp:
            m=Path(tmp)/"manifest.csv";manifest(m,replace(eligible(),symbol="0050"))
            with self.assertRaises(ValueError):read_manifest(m)
    def test_trend_mirror_and_no_future(self):
        e=eligible()
        for d,side in ((1,"LONG"),(-1,"SHORT")):
            s=trending(e,d)
            self.assertEqual(regime(s.bars[:25]),("trend",d))
            self.assertEqual(decision(s.bars[:25],"regime_router"),(side,"trend"))
            changed=replace(s,bars=s.bars[:25]+tuple(replace(b,close=1,low=1) for b in s.bars[25:]))
            self.assertEqual(decision(s.bars[:25],"regime_router"),decision(changed.bars[:25],"regime_router"))
    def test_range_bounce_routes_separately(self):
        e=eligible();p=list(trending(e).bars[:21])
        values=[50+(.1 if i%2 else -.1) for i in range(19)]+[49.9,49.96]
        p=[replace(b,open=v,close=v,high=v+.01,low=v-.01) for b,v in zip(p,values)]
        self.assertEqual(regime(p)[0],"range")
        self.assertEqual(decision(p,"range_only")[0],"LONG")
        self.assertEqual(decision(p,"regime_router")[0],"LONG")
        self.assertIsNone(decision(p,"trend_only")[0])
    def test_unknown_not_an_implicit_trade(self):
        e=eligible();s=parse_fugle_day(payload(e),e).session
        self.assertEqual(regime(s.bars[:25]),("unknown",0))
        self.assertIsNone(decision(s.bars[:25],"regime_router")[0])
    def test_slot_denominator_and_historical_short_permissions(self):
        e=eligible(long=True,short=False);x=InputDay(e,trending(e,-1))
        for r in ROUTES:
            ss,c=build_sessions([x],r)
            self.assertFalse(ss[0].signals);self.assertEqual(c["slots"],23)
            self.assertEqual(c["slots"],c.get("eligibility_excluded",0)+c.get("abstain",0)+c.get("price_excluded",0))
    def test_frozen_router_and_date_split_no_deployment(self):
        ss,_=fixtures(84);ds=[InputDay(eligible(s.bars[0].at.date()),Session(s.bars,())) for s in ss]
        q={"complete_coverage":True,"expected_symbol_days":84,"usable_symbol_days":84}
        result=report(ds,R,holdout=24,final_days=24,source="synthetic_fixture",coverage=q)
        self.assertEqual(result["split_days"],[36,24,24]);self.assertEqual(result["status"],"FIXTURE_ONLY")
        self.assertFalse(result["deploy_allowed"]);self.assertEqual(result["frozen_route"],"regime_router")
        for block in result["blocks"].values():
            slots={x["opportunities"]["slots"] for x in block["routes"].values()}
            self.assertEqual(len(slots),1)
        if result["numeric_screen_passed"]:self.assertEqual(result["status"],"FIXTURE_ONLY")


class PrivateReadTests(unittest.TestCase):
    def test_bounded_pacing_and_transport_failure(self):
        from v109.private_history_r03 import retrieve
        days=[date(2025,1,6)+timedelta(days=i) for i in range(4)]
        expected={("1234",d):eligible(d) for d in days}
        calls=[];t=[0.]
        class Client:
            def historical_candles(self,symbol,day,*,timeframe):
                calls.append(t[0])
                if len(calls)==3:raise RuntimeError("private payload not printed")
                return payload(eligible(day))
        def sleep(n):t[0]+=n
        ds,q=retrieve(Client(),expected,allowed=lambda:True,monotonic=lambda:t[0],sleep=sleep)
        self.assertEqual(calls,[0.,2.1,4.2]);self.assertEqual(len(ds),2)
        self.assertFalse(q["complete_coverage"]);self.assertEqual(q["exclusions"],{"transport_stop":1,"unrequested":1})
        self.assertFalse(q["raw_saved"])
    def test_window_closed_and_request_cap(self):
        from v109.private_history_r03 import retrieve,off_hours
        e=eligible()
        self.assertFalse(off_hours(datetime.combine(e.day,time(10),TW)))
        self.assertTrue(off_hours(datetime.combine(e.day,time(20),TW)))
        class Client:
            def historical_candles(self,*a,**k):raise AssertionError("must not be called")
        ds,q=retrieve(Client(),{(e.symbol,e.day):e},allowed=lambda:False,monotonic=lambda:0,sleep=lambda n:None)
        self.assertFalse(ds);self.assertEqual(q["requests_attempted"],0)
        with self.assertRaises(ValueError):
            retrieve(Client(),{i:e for i in range(151)},allowed=lambda:True,monotonic=lambda:0,sleep=lambda n:None)

if __name__=="__main__":unittest.main()

"""Offline scanner coverage regression. All prices, responses, times and
symbols are synthetic. Never call real transport, audit, or push."""
import os
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch
from v1071.scanner import scan_real, _candidate_rows, TW

NOW = datetime(2026,12,1,10,0,tzinfo=TW)
DAY = NOW.date().isoformat()
ROWS = [dict(symbol=str(1000+i),date="2026-11-30",change=3,volume=10000-i)
        for i in range(12)]
# Peers excluded from previous-day prefilter, not from industry comparison.
ROWS += [dict(symbol=s,date="2026-11-30",change=0,volume=20000-i)
         for i,s in enumerate(("9001","9002"))]
DAILY = {"rows":ROWS}
CFG = {"broker_permission_verified":True,"broker_sell_first_verified":True}

class FakeClient:
    def __init__(self, sector_fail=False, direction=1):
        self.calls=[]
        self.sector_fail=sector_fail
        self.direction=direction
    def ticker(self,s):
        self.calls.append(("ticker",s))
        if s=="IX0001":
            return dict(symbol=s,type="INDEX",exchange="TWSE",date=DAY)
        return dict(symbol=s,type="EQUITY",date=DAY,securityStatus="NORMAL",
                    exchange="TWSE",industry="01",canDayTrade=True)
    def tickers(self, **kw):
        self.calls.append(("sector",kw["industry"]))
        return {"date":DAY,"data":[{"symbol":"9001"},{"symbol":"9002"}]}
    def quote(self,s):
        self.calls.append(("quote",s))
        d=self.direction if not (self.sector_fail and s=="9002") else -self.direction
        q=dict(symbol=s,date=DAY,type="INDEX" if s=="IX0001" else "EQUITY",
               previousClose=100,closePrice=106 if d==1 else 94,
               avgPrice=104 if d==1 else 96,lastTrade={"time":int(NOW.timestamp()*1e6)},
               lastUpdated=int(NOW.timestamp()*1e6))
        return q
    def minute_candles(self,s):
        self.calls.append(("candles",s))
        rows=[]
        # First five rising bars with 3% gap; full close, sufficient volume.
        for i in range(5):
            o=103+i*.3; close=o+.3; high=close; low=o-.1
            if self.direction==-1:
                o,close,high,low=200-o,200-close,200-low,200-high
            rows.append(dict(date=NOW.replace(hour=9,minute=i).isoformat(),
                             open=o,high=high,low=low,close=close,volume=300))
        for i,(o,h,l,c) in enumerate(((104.5,106,104.4,105.5),(105.5,106,104.5,105.5)),5):
            if self.direction==-1:
                o,h,l,c=200-o,200-l,200-h,200-c
            rows.append(dict(date=NOW.replace(hour=9,minute=i).isoformat(),
                             open=o,high=h,low=l,close=c,volume=100))
        return dict(symbol=s,date=DAY,timeframe="1",data=rows)


class AffordableMixin:
    """Scale synthetic quote/bar price levels without changing strategy geometry."""
    price_factor = .8
    def quote(self, s):
        q = super().quote(s)
        for field in ("previousClose", "closePrice", "avgPrice"):
            q[field] *= self.price_factor
        return q
    def minute_candles(self, s):
        data = super().minute_candles(s)
        for row in data["data"]:
            for field in ("open", "high", "low", "close"):
                row[field] *= self.price_factor
        return data

class ExpandedCoverageTests(unittest.TestCase):
    def scan(self,client,**kwargs):
        with patch.dict(os.environ,{"FUGLE_PRIVATE_USE_CONFIRMED":"YES"}):
            return scan_real(CFG,client=client,now=NOW,daily=DAILY,clock=lambda:NOW,**kwargs)[0]

    def test_default_top_five_and_candidate_keeps_all_five(self):
        baseline,_=_candidate_rows(DAILY,DAY)
        for slot in range(51):
            expanded,_=_candidate_rows(DAILY,DAY,coverage_slot=slot)
            self.assertEqual(expanded[:5],baseline)
            self.assertEqual(len({x["symbol"] for x in expanded}),7)

    def test_coverage_rotation_reaches_all_eligible(self):
        symbols=set()
        for slot in range(4):
            picks,_=_candidate_rows(DAILY,DAY,coverage_slot=slot)
            symbols.update(r["symbol"] for r in picks)
        self.assertEqual(len(symbols),12)

    def test_full_strategy_unchanged_for_long_and_short(self):
        for d,expected in ((1,"LONG_CONDITIONS"),(-1,"SHORT_CONDITIONS")):
            with self.subTest(direction=d):
                base=FakeClient(direction=d); candidate=FakeClient(direction=d)
                b=self.scan(base); c=self.scan(candidate,coverage_slot=0)
                self.assertEqual(len(b),5)
                self.assertEqual(len(c),5)
                self.assertEqual(c[:5],b)
                self.assertTrue(all(x["direction"]==expected and len(x["checks"])==9
                                    and all(v is True for v in x["checks"].values()) for x in c))
                self.assertEqual(len(base.calls),32)
                self.assertEqual(len(candidate.calls),32)

    def test_sector_failure_skips_redundant_calls_not_safety(self):
        base=FakeClient(sector_fail=True); candidate=FakeClient(sector_fail=True)
        self.assertEqual(self.scan(base),[])
        diag={}
        self.assertEqual(self.scan(candidate,coverage_slot=0,diagnostics=diag),[])
        self.assertEqual(len(base.calls),32)
        self.assertEqual(len(candidate.calls),30)
        self.assertEqual(diag["覆蓋研究節省行情請求"],14)
        self.assertFalse(any(method=="candles" for method,_ in candidate.calls))

    def test_invalid_slots_and_ambiguous_rows(self):
        for v in (-1,51,True,0.5):
            with self.assertRaises(ValueError):
                _candidate_rows(DAILY,DAY,coverage_slot=v)
        picks,_=_candidate_rows({"rows":ROWS+[ROWS[0]]},DAY,coverage_slot=0)
        self.assertEqual(picks,[])

    def test_wrong_day_and_small_pool(self):
        self.assertEqual(_candidate_rows(DAILY,"2026-12-02",coverage_slot=0)[0],[])
        short={"rows":ROWS[:3]+ROWS[-2:]}
        self.assertEqual(_candidate_rows(short,DAY,coverage_slot=0),_candidate_rows(short,DAY))


    def test_budget_counts_failed_calls_and_blocks_46th(self):
        from v1071.scanner import _CoverageBudget
        c=FakeClient(); b=_CoverageBudget(c)
        for _ in range(45):
            b.quote("9001")
        with self.assertRaises(RuntimeError):
            b.quote("9001")
        self.assertEqual((b.calls,len(c.calls)),(45,45))
        class Failed:
            def quote(self,s): raise TimeoutError()
        b=_CoverageBudget(Failed())
        with self.assertRaises(TimeoutError):
            b.quote("9001")
        self.assertEqual(b.calls,1)

    def test_public_snapshot_timeout_once_only(self):
        from v1071.scanner import _get_daily_candidate
        from urllib.error import URLError
        for exc in (TimeoutError(), URLError(TimeoutError())):
            with patch("v1071.scanner._get_daily",side_effect=[exc,DAILY]) as f:
                self.assertEqual(_get_daily_candidate(),DAILY)
                self.assertEqual(f.call_count,2)
        for exc in (ValueError(),URLError("no connection")):
            with patch("v1071.scanner._get_daily",side_effect=exc) as f:
                with self.assertRaises(type(exc)):
                    _get_daily_candidate()
                self.assertEqual(f.call_count,1)
        with patch("v1071.scanner._get_daily",side_effect=TimeoutError()) as f:
            with self.assertRaises(TimeoutError):
                _get_daily_candidate()
            self.assertEqual(f.call_count,2)

    def test_stale_stock_skips_candles(self):
        class OldStock(FakeClient):
            def quote(self,s):
                q=super().quote(s)
                if s not in ("IX0001","9001","9002"):
                    q["lastTrade"]["time"]-=91_000_000
                return q
        c=OldStock(); diag={}
        self.assertEqual(self.scan(c,coverage_slot=0,diagnostics=diag),[])
        self.assertEqual(diag["覆蓋研究節省行情請求"],7)
        self.assertFalse(any(method=="candles" for method,_ in c.calls))

    def test_peer_timestamp_not_renewed_at_final_evaluation(self):
        class OldPeer(FakeClient):
            def quote(self,s):
                q=super().quote(s)
                if s in ("9001","9002"):
                    q["lastTrade"]["time"]-=85_000_000
                return q
        c=OldPeer(); diag={}
        # Peer checks are still fresh. Advance time at the first candle return.
        clock=[NOW]
        orig=c.minute_candles
        def candles(s):
            x=orig(s)
            clock[0]=NOW+timedelta(seconds=6)
            return x
        c.minute_candles=candles
        with patch.dict(os.environ,{"FUGLE_PRIVATE_USE_CONFIRMED":"YES"}):
            results,_=scan_real(CFG,client=c,now=NOW,daily=DAILY,
                clock=lambda:clock[0],coverage_slot=0,diagnostics=diag)
        self.assertEqual(results,[])
        self.assertEqual(diag["覆蓋研究同業最終驗證失敗"],1)

    def test_stale_index_revalidated_within_budget(self):
        class MovingIndex(FakeClient):
            def __init__(self):
                super().__init__()
                self.clock=NOW
                self.index_calls=0
            def quote(self,s):
                q=super().quote(s)
                stamp=int(self.clock.timestamp()*1e6)
                q["lastTrade"]["time"]=stamp
                q["lastUpdated"]=stamp
                if s=="IX0001":
                    self.index_calls+=1
                    if self.index_calls==1:
                        q["lastUpdated"]-=89_000_000
                return q
            def minute_candles(self,s):
                self.clock+=timedelta(seconds=2)
                return super().minute_candles(s)
        c=MovingIndex(); diag={}
        with patch.dict(os.environ,{"FUGLE_PRIVATE_USE_CONFIRMED":"YES"}):
            results,_=scan_real(CFG,client=c,now=NOW,daily=DAILY,
                clock=lambda:c.clock,coverage_slot=0,diagnostics=diag)
        self.assertEqual(len(results),5)
        self.assertEqual(c.index_calls,2)
        self.assertEqual(len(c.calls),33)
        self.assertEqual(diag["覆蓋研究大盤重新驗證"],1)


    def test_additional_candidate_can_pass_when_original_five_fail(self):
        class Mixed(FakeClient):
            def quote(self,s):
                q=super().quote(s)
                if s in {str(1000+i) for i in range(5)}:
                    q["avgPrice"]=107
                return q
        c=Mixed(); diag={}
        results=self.scan(c,coverage_slot=0,diagnostics=diag)
        self.assertEqual([x["symbol"] for x in results],["1005"])
        self.assertTrue(all(v is True for v in results[0]["checks"].values()))
        self.assertEqual(len(c.calls),38)
        self.assertEqual(diag["覆蓋研究優先保留已有訊號"],1)
        self.assertNotIn(("ticker","1006"),c.calls)

    def test_two_extras_if_no_signal_and_no_delay(self):
        class NoVWAP(FakeClient):
            def quote(self,s):
                q=super().quote(s)
                q["avgPrice"]=107
                return q
        c=NoVWAP()
        self.assertEqual(self.scan(c,coverage_slot=0),[])
        self.assertEqual(len(c.calls),44)

    def test_late_round_skips_additional_stocks(self):
        class Slow(FakeClient):
            def __init__(self):
                super().__init__(); self.clock=NOW
            def quote(self,s):
                q=super().quote(s)
                q["avgPrice"]=107
                q["lastTrade"]["time"]=int(self.clock.timestamp()*1e6)
                q["lastUpdated"]=int(self.clock.timestamp()*1e6)
                return q
            def minute_candles(self,s):
                self.clock+=timedelta(seconds=13)
                return super().minute_candles(s)
        c=Slow(); diag={}
        with patch.dict(os.environ,{"FUGLE_PRIVATE_USE_CONFIRMED":"YES"}):
            results,_=scan_real(CFG,client=c,now=NOW,daily=DAILY,
                clock=lambda:c.clock,coverage_slot=0,diagnostics=diag)
        self.assertEqual(results,[])
        self.assertEqual(diag["覆蓋研究額外掃描時間不足"],1)
        self.assertNotIn(("ticker","1005"),c.calls)

if __name__=="__main__":
    unittest.main()

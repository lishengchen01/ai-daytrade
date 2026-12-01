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
                self.assertEqual(len(c),7)
                self.assertEqual(c[:5],b)
                self.assertTrue(all(x["direction"]==expected and len(x["checks"])==9
                                    and all(v is True for v in x["checks"].values()) for x in c))
                self.assertEqual(len(base.calls),32)
                self.assertEqual(len(candidate.calls),44)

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

if __name__=="__main__":
    unittest.main()

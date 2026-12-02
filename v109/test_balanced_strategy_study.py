import unittest
from datetime import datetime,timedelta
from v1071.strategy import TW
from v109.balanced_strategy_study import compare,prior_filter

def fixture(short=False,strict=False):
    now=datetime(2026,12,2,9,12,tzinfo=TW)
    symbol="9999";day=now.date().isoformat()
    def price(x):return 200-x if short else x
    def bar(i,o,h,l,c,v):
        x=[price(o),price(h),price(l),price(c)]
        return dict(date=now.replace(minute=i).isoformat(),open=x[0],high=max(x[1:3]),low=min(x[1:3]),close=x[3],volume=v)
    o=103 if strict else 101.5
    high=104 if strict else 103
    low=102.5 if strict else 101
    close=103.9 if strict else 102.5
    bars=[bar(i,o,high,low,close,24 if strict else 12) for i in range(5)]
    bars.extend([bar(5,high,high+.6,high-.1,high+.5,15),bar(6,high+.5,high+.6,high,high+.2,15)])
    q=dict(sample=True,symbol=symbol,date=day,previousClose=100,closePrice=price(high+.5),
           avgPrice=price(high-.3),lastTrade={"time":int(now.timestamp()*1000000)})
    c=dict(sample=True,symbol=symbol,date=day,data=bars)
    d=-1 if short else 1
    ctx=dict(sample=True,trading_date=day,is_trade_day=True,verified_at=now.isoformat(),
        source="synthetic",eligibility_source="synthetic",market_direction=d,sector_directions={symbol:d},
        eligibility={symbol:dict(date=day,buy_then_sell=True,sell_then_buy=True)},licensed_private_use=True)
    return [symbol,q,c,1000,ctx,now]

class BalancedTests(unittest.TestCase):
    def test_b_wider_opening_both_directions(self):
        for short in (False,True):
            out=compare(*fixture(short))
            self.assertFalse(out["A"]["research_pass"])
            self.assertTrue(out["B"]["research_pass"])
            self.assertEqual({k for k,v in out["A"]["checks"].items() if not v},
                             {"gap2to4","close_end_wick20pct","first5m_volume10pct"})
            for r in out.values():
                self.assertEqual(r["direction"],"WAIT")
                self.assertTrue(r["sample"])
                self.assertFalse(r["place_order"])
    def test_strict_match_also_b(self):
        for short in (False,True):
            out=compare(*fixture(short,True))
            self.assertTrue(all(r["research_pass"] for r in out.values()))
    def test_missing_license_never_passes(self):
        x=fixture();x[4]["licensed_private_use"]=False
        self.assertFalse(compare(*x)["B"]["research_pass"])
    def test_missing_eligibility_never_passes(self):
        x=fixture(True);x[4]["eligibility"][x[0]]["sell_then_buy"]=False
        self.assertFalse(compare(*x)["B"]["research_pass"])
    def test_stale_quote_and_missing_opening(self):
        x=fixture();x[1]["lastTrade"]["time"]-=91000000
        self.assertFalse(compare(*x)["B"]["research_pass"])
        x=fixture();x[2]["data"].pop(0)
        self.assertFalse(compare(*x)["B"]["research_pass"])
    def test_sector_vwap_and_retest_remain(self):
        x=fixture();x[4]["sector_directions"][x[0]]=0
        self.assertFalse(compare(*x)["B"]["research_pass"])
        x=fixture();x[1]["avgPrice"]=x[1]["closePrice"]
        self.assertFalse(compare(*x)["B"]["research_pass"])
        x=fixture();x[2]["data"]=x[2]["data"][:5]
        self.assertFalse(compare(*x)["B"]["research_pass"])
    def test_reject_nonfixture(self):
        x=fixture();x[1]["sample"]=False
        with self.assertRaises(ValueError):compare(*x)
    def test_prior_filter(self):
        self.assertEqual(prior_filter(dict(sample=True,change=-1.5,volume=500)),{"A":False,"B":True})
        self.assertEqual(prior_filter(dict(sample=True,change=3,volume=499)),{"A":False,"B":False})
        with self.assertRaises(ValueError):prior_filter(dict(change=3,volume=500))

if __name__=="__main__":unittest.main()

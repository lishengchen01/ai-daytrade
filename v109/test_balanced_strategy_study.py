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


class CandidateEngineTests(unittest.TestCase):
    def input_fixture(self,short=False,strict=False):
        # Fictional in-memory fixtures, no scanner/sender or real data access.
        from v1071.strategy import evaluate, evaluate_balanced_candidate
        x=fixture(short,strict)
        for i in (1,2,4):x[i]["sample"]=False
        return x,evaluate,evaluate_balanced_candidate
    def test_both_directions_strict_default(self):
        for short in (False,True):
            x,a,b=self.input_fixture(short)
            self.assertEqual(a(*x)["direction"],"WAIT")
            out=b(*x)
            self.assertEqual(out["direction"],"BALANCED_SHORT_PREVIEW" if short else "BALANCED_LONG_PREVIEW")
            self.assertEqual(len(out["checks"]),9)
            self.assertTrue(all(out["checks"].values()))
            self.assertFalse(out["place_order"])
            self.assertFalse(out["trade_action_enabled"])
            self.assertNotIn("gap2to4",out["checks"])
            x,a,b=self.input_fixture(short,True)
            self.assertEqual(a(*x)["direction"],"SHORT_CONDITIONS" if short else "LONG_CONDITIONS")
            self.assertIn("gap2to4",a(*x)["checks"])
    def test_preview_sample_block(self):
        for i in (1,2,4):
            x,a,b=self.input_fixture()
            x[i]["sample"]=True
            self.assertEqual(b(*x)["direction"],"WAIT")
    def test_preview_stale_future(self):
        for delta in (-91,1):
            x,a,b=self.input_fixture()
            x[1]["lastTrade"]["time"]+=delta*1000000
            self.assertEqual(b(*x)["direction"],"WAIT")
    def test_preview_safety_gates(self):
        for mutate in (
            lambda x:x[4].update(licensed_private_use=False),
            lambda x:x[4].update(is_trade_day=False),
            lambda x:x[4].update(market_direction=0),
            lambda x:x[4]["sector_directions"].update({x[0]:0}),
            lambda x:x[4]["eligibility"][x[0]].update(sell_then_buy=False),
            lambda x:x[4].update(verified_at=(x[5]-timedelta(seconds=91)).isoformat()),
            lambda x:x[1].update(isTrial=True),
            lambda x:x[1].update(tradingHalt={"isHalted":True}),
            lambda x:x[1].update(avgPrice=x[1]["closePrice"]),
            lambda x:x[2].update(data=x[2]["data"][:5]),
            lambda x:x[2]["data"].pop(0),
        ):
            x,a,b=self.input_fixture(True)
            mutate(x)
            self.assertEqual(b(*x)["direction"],"WAIT")

if __name__=="__main__":unittest.main()

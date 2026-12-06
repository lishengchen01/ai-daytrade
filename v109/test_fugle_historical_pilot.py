import unittest
from datetime import date,datetime,timedelta
from urllib.parse import urlparse,parse_qs
from v1071.fugle import FugleClient
from v1071.strategy import TW
from v109.fugle_historical_pilot import inspect_equity_minutes,pilot

DAY=date(2026,12,4); PREV=date(2026,12,3)
START=datetime(2026,12,4,9,tzinfo=TW)
NOW=datetime(2026,12,6,13,tzinfo=TW)
def minute(i,**kwargs):
    return dict(date=(START+timedelta(minutes=i)).isoformat(),open=100,high=102,low=98,close=101,volume=2,average=100,**kwargs)
def payload(frame,rows):
    return dict(symbol="2330",exchange="TWSE",type="EQUITY",timeframe=frame,sort="asc",data=rows)
def daily():
    return payload("D",[dict(date=PREV.isoformat(),open=100,high=102,low=98,close=100,volume=1234567)])
class HistoricalPilot(unittest.TestCase):
    def test_auction_and_lot_units(self):
        r=inspect_equity_minutes(payload("1",[minute(i) for i in (*range(265),270)]),"2330",DAY)
        self.assertEqual(r["unresolved_continuous_gaps"],0)
        self.assertEqual(r["scheduled_auction_minutes"],5)
        self.assertTrue(r["closing_print_present"])
        self.assertEqual(r["opening_board_lot_shares"],10000)
        self.assertEqual(r["session_board_lot_shares"],532000)
    def test_missing_average_and_minutes(self):
        rows=[minute(0),minute(3),minute(270)]
        del rows[1]["average"];rows[2]["average"]=105
        r=inspect_equity_minutes(payload("1",rows),"2330",DAY)
        self.assertEqual(r["unresolved_continuous_gaps"],263)
        self.assertEqual(r["average_missing_count"],1)
        self.assertEqual(r["average_outside_observed_range_count"],1)
    def test_invalid_rows_rejected(self):
        for rows in ([minute(265)],[minute(0),minute(0)],[minute(3),minute(2)]):
            with self.assertRaises(ValueError):inspect_equity_minutes(payload("1",rows),"2330",DAY)
        r=minute(0);r["volume"]=0
        with self.assertRaises(ValueError):inspect_equity_minutes(payload("1",[r]),"2330",DAY)
    def test_two_calls_and_aggregate_only(self):
        calls=[]
        def transport(path):
            calls.append(path);q=parse_qs(urlparse(path).query)
            self.assertEqual(q["from"],q["to"])
            return payload("1",[minute(0),minute(270)]) if q["timeframe"]==["1"] else daily()
        c=FugleClient(key="fixture-not-a-real-key",transport=transport)
        r=pilot(c,"2330",DAY,PREV,now=NOW,session_confirmed=True,ordinary_equity_confirmed=True)
        self.assertEqual(len(calls),2)
        self.assertIn("adjusted=false",calls[1])
        self.assertTrue(r["volume_units_normalized"])
        self.assertFalse(r["volume_populations_identical"] or r["mixed_volume_gate_approved"] or r["real_replay_approved"] or r["raw_saved"])
        self.assertNotIn("opening_board_lot_shares",r)
        self.assertNotIn("symbol",r)
        with self.assertRaises(ValueError):pilot(c,"2330",DAY,PREV,now=NOW,session_confirmed=False,ordinary_equity_confirmed=True)
        self.assertEqual(len(calls),2)
if __name__=="__main__":unittest.main()

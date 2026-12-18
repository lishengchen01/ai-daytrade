"""Deterministic engineering fixture -- not historical stock data."""
import unittest
from datetime import date, datetime, timedelta
from dataclasses import replace
from tempfile import TemporaryDirectory
from pathlib import Path
import csv
from v109.attack_defense_replay import (
    Bar, Signal, Session, Rules, TW, START, N_BARS, POLICIES,
    simulate, research_cycle, validate_session, read_local, _price_plan
)

R=Rules(.01,2,10,.5,10,8,12)

def fixture(day,mode=0):
    start=datetime.combine(day,START,TW)
    bars=[Bar(start+timedelta(minutes=i),50,50.1,49.9,50,1000)
          for i in range(N_BARS)]
    events=[]
    for j,i in enumerate(range(20,240,20)):
        d=1 if (j+mode)%2==0 else -1
        events.append(Signal(bars[i].at,"LONG" if d==1 else "SHORT"))
        # Each signal generated BEFORE these future bars. Scenarios cover
        # continuation, whipsaw, adverse gap and flat/no target.
        if (j+mode)%4==0:
            bars[i]=replace(bars[i],high=50.4,close=50.35)
            bars[i+1]=replace(bars[i+1],open=50.35,high=50.7,low=50.3,close=50.6)
        elif (j+mode)%4==1:
            bars[i]=replace(bars[i],low=49.6,close=49.65)
            bars[i+1]=replace(bars[i+1],open=49.65,high=49.7,low=49.3,close=49.4)
        elif (j+mode)%4==2:
            bars[i]=replace(bars[i],low=49.2,high=50.8)
        else:
            bars[i]=replace(bars[i],open=49.7,low=49.6,close=49.7)
    return Session(tuple(bars),tuple(events))

def fixtures(n=48):
    dates=[];d=date(2026,1,5)
    while len(dates)<n:
        if d.weekday()<5:dates.append(d)
        d+=timedelta(days=1)
    return [fixture(d,i%4) for i,d in enumerate(dates)]

class AttackDefense(unittest.TestCase):
    def setUp(self):
        self.s=fixture(date(2026,1,5))
    def simple(self,i,side="LONG",changes=None):
        b=list(self.s.bars)
        # Flat clean session; modifications represent future bars.
        b=[Bar(x.at,50,50.1,49.9,50,1000) for x in b]
        for idx,fields in (changes or {}).items():b[idx]=replace(b[idx],**fields)
        return Session(tuple(b),(Signal(b[i].at,side),))
    def test_complete_fixture_and_all_policies(self):
        self.assertEqual(validate_session(self.s),date(2026,1,5))
        for p in POLICIES:
            self.assertIsInstance(simulate(self.s,R,p)[0],list)
    def test_missing_bar_and_duplicate_signal_blocked(self):
        with self.assertRaises(ValueError):
            validate_session(replace(self.s,bars=self.s.bars[:-1]))
        with self.assertRaises(ValueError):
            validate_session(replace(self.s,signals=self.s.signals*2))
    def test_ambiguous_bar_stop_first_both_directions(self):
        for side in ("LONG","SHORT"):
            s=self.simple(20,side,{20:{"high":51,"low":49}})
            t,_=simulate(s,R,"fixed_1r")
            self.assertEqual(t[0][3],"stop");self.assertLess(t[0][2],0)
    def test_adverse_gap_beyond_planned_loss(self):
        s=self.simple(20,changes={21:{"open":48,"low":47.9,"high":48.1,"close":48}})
        t,_=simulate(s,R,"fixed_1r")
        self.assertLess(t[0][2],-1)
    def test_next_bar_cost_chase_rejects(self):
        s=self.simple(20,changes={20:{"open":50.4,"high":50.45,"low":50.35,"close":50.4}})
        b,_=simulate(s,R,"fixed_1r");c,k=simulate(s,R,"fixed_1r_cost_chase")
        self.assertEqual(len(b),1);self.assertFalse(c);self.assertEqual(k["price_or_chase"],1)
    def test_same_direction_conflict_no_trade(self):
        s=self.simple(20)
        s=replace(s,signals=(s.signals[0],Signal(s.signals[0].at,"SHORT")))
        t,k=simulate(s,R,"fixed_1r")
        self.assertFalse(t);self.assertEqual(k["conflict"],1)
    def test_price_limit_both_signal_and_fill(self):
        s=self.simple(20)
        b=[replace(x,open=101,high=101.1,low=100.9,close=101) for x in s.bars]
        self.assertFalse(simulate(replace(s,bars=tuple(b)),R,"fixed_1r")[0])
    def test_structure_uses_closed_prefix(self):
        s=self.simple(20)
        x=_price_plan(s.bars[:20],R,1,"structure_atr_1r")
        altered=self.simple(20,changes={20:{"high":100,"low":1}})
        self.assertEqual(x,_price_plan(altered.bars[:20],R,1,"structure_atr_1r"))
    def test_trail_never_backdates_stop(self):
        # Structure plan risk .1, target 50.1, entry 50.0. Use zero
        # fixture costs; a .06 close tightens stop only for next minute.
        r=replace(R,entry_bps=0,exit_bps=0)
        s=self.simple(20,changes={20:{"high":50.08,"low":49.95,"close":50.06},
                                  21:{"high":50.07,"low":49.99}})
        t,_=simulate(s,r,"structure_atr_trail")
        self.assertEqual(t[0][0],s.bars[21].at)
        self.assertEqual(t[0][3],"stop")
    def test_end_of_window_forced_exit(self):
        s=self.simple(259)
        t,_=simulate(s,R,"fixed_1r")
        self.assertEqual(t[0][0],s.bars[-1].at);self.assertEqual(t[0][3],"time")
    def test_stress_cost_reduces_frozen_control_result(self):
        a,_=simulate(self.s,R,"fixed_1r")
        b,_=simulate(self.s,R,"fixed_1r",cost_multiplier=2)
        self.assertEqual(len(a),len(b));self.assertGreater(sum(x[1] for x in a),sum(x[1] for x in b))
    def test_discovery_winner_immutable_on_holdout_alteration(self):
        s=fixtures(26)
        a=research_cycle(s,R,source="synthetic_fixture",holdout_days=6)
        changed=s[:-6]+[replace(x,signals=()) for x in s[-6:]]
        b=research_cycle(changed,R,source="synthetic_fixture",holdout_days=6)
        self.assertEqual(a["frozen_candidate"],b["frozen_candidate"])
        self.assertEqual(a["discovery"],b["discovery"])
        self.assertEqual(b["holdout_control"]["trades"],0)
        self.assertEqual(a["status"],"FIXTURE_ONLY")
        self.assertFalse(a["deploy_allowed"])
    def test_small_holdout_never_promoted(self):
        a=research_cycle(fixtures(10),R,source="authorized_local_unverified",holdout_days=3)
        self.assertEqual(a["status"],"NO_PROMOTION")
    def test_csv_read_no_raw_output_or_missing_session(self):
        with TemporaryDirectory() as root:
            b=Path(root)/"b.csv";e=Path(root)/"e.csv"
            with b.open("w",newline="") as f:
                w=csv.writer(f);w.writerow(["symbol","start","open","high","low","close","volume"])
                for x in self.s.bars:w.writerow(["FIXTURE",x.at.isoformat(),x.open,x.high,x.low,x.close,x.volume])
            with e.open("w",newline="") as f:
                w=csv.writer(f);w.writerow(["symbol","signal_at","side"])
                for x in self.s.signals:w.writerow(["FIXTURE",x.at.isoformat(),x.side])
            self.assertEqual(read_local(b,e),[self.s])
            with e.open("a") as f:f.write("UNMATCHED,"+self.s.signals[0].at.isoformat()+",LONG\n")
            with self.assertRaises(ValueError):read_local(b,e)

if __name__=="__main__":unittest.main()

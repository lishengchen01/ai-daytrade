"""New deterministic stochastic fixtures, not real market observations."""
from datetime import date,datetime,timedelta
from dataclasses import replace
import random
import unittest
from v109.attack_defense_replay import Bar,Signal,Session,Rules,TW,START,N_BARS
from v109.cost_regime_replay import MODES,simulate,evaluate,cycle,_plan,_confirm

R=Rules(.01,2,10,.5,10,8,12)
REGIMES=("trend","range","whipsaw","gap_shock")

def fixture(day,seed,regime):
    rng=random.Random(seed)
    start=datetime.combine(day,START,TW)
    price=rng.choice((25.,50.,75.))
    anchor=price;drift=rng.choice((-1,1));bars=[]
    for i in range(N_BARS):
        op=price
        if regime=="trend":delta=op*(drift*.00065+rng.gauss(0,.0015))
        elif regime=="range":delta=.10*(anchor-op)+op*rng.gauss(0,.0016)
        elif regime=="whipsaw":delta=op*(.0013*(1 if (i//6)%2 else -1)+rng.gauss(0,.0022))
        else:
            if i in (67,137,211):op*=1+rng.choice((-1,1))*.009
            delta=op*rng.gauss(0,.0028)
        close=max(1.,op+delta)
        wiggle=op*abs(rng.gauss(.0009,.0005))
        high=max(op,close)+wiggle;low=max(.01,min(op,close)-wiggle)
        vol=max(1,round(rng.lognormvariate(7,.55)*(1+min(3,abs(delta/op)*100))))
        bars.append(Bar(start+timedelta(minutes=i),op,high,low,close,vol))
        price=close
    signals=[]
    for i in range(20,254,14):
        # No future-derived labelling, choose side based only on prefix.
        move=bars[i-1].close-bars[i-6].close
        if move:signals.append(Signal(bars[i].at,"LONG" if move>0 else "SHORT"))
    return Session(tuple(bars),tuple(signals))

def fixtures(n=84):
    days=[];d=date(2025,1,6)
    while len(days)<n:
        if d.weekday()<5:days.append(d)
        d+=timedelta(days=1)
    labels={d:REGIMES[i%len(REGIMES)] for i,d in enumerate(days)}
    return [fixture(d,74123+i*139,labels[d]) for i,d in enumerate(days)],labels

def clean_session(event=20,side="LONG",changes=None):
    start=datetime(2025,1,6,9,tzinfo=TW)
    bars=[Bar(start+timedelta(minutes=i),50,50.15,49.85,50,1000) for i in range(N_BARS)]
    for i,fields in (changes or {}).items():bars[i]=replace(bars[i],**fields)
    return Session(tuple(bars),(Signal(bars[event].at,side),))

class R02(unittest.TestCase):
    def test_cost_floor_respects_cap_even_under_stress(self):
        s=clean_session()
        p=_plan(s.bars[:20],50,R,1,"floor_1r",1)
        self.assertIsNotNone(p);self.assertLessEqual(p[3],.5)
        self.assertIsNone(_plan(s.bars[:20],50,R,1,"floor_1r",2))
        for d in (-1,1):
            p=_plan(s.bars[:20],50,R,d,"floor_1p5r",2)
            self.assertIsNotNone(p);self.assertLessEqual(p[3],.5)
    def test_very_narrow_atr_abstains_no_widen(self):
        s=clean_session()
        bars=tuple(replace(b,high=50.001,low=49.999) for b in s.bars)
        self.assertIsNone(_plan(bars[:20],50,R,1,"floor_1p5r",1))
    def test_common_denominator_matches_one_share_net(self):
        for mode in MODES:
            s=clean_session(changes={20:{"close":50.1,"volume":1600},22:{"low":49.2,"high":50.8}})
            trades,_=simulate(s,R,mode)
            for t in trades:self.assertAlmostEqual(t.common_r,t.net/.5)
    def test_volume_filter_waits_completed_bar(self):
        s=clean_session(changes={20:{"close":50.1,"volume":1600},21:{"high":51,"low":49}})
        self.assertTrue(_confirm(s.bars,20,1,R,"delay_volume"))
        self.assertFalse(_confirm(s.bars,20,-1,R,"delay_volume"))
        t,_=simulate(s,R,"delay_volume")
        self.assertGreaterEqual(t[0].at,s.bars[21].at)
        changed=replace(s,bars=s.bars[:21]+tuple(replace(b,volume=1) for b in s.bars[21:]))
        self.assertEqual(_confirm(s.bars,20,1,R,"delay_volume"),_confirm(changed.bars,20,1,R,"delay_volume"))
    def test_failed_breakout_veto_both_directions(self):
        a=clean_session(changes={19:{"close":50.2,"high":50.3},20:{"close":50.0}})
        self.assertFalse(_confirm(a.bars,20,1,R,"delay_false_break_veto"))
        b=clean_session(side="SHORT",changes={19:{"close":49.8,"low":49.7},20:{"close":50.0}})
        self.assertFalse(_confirm(b.bars,20,-1,R,"delay_false_break_veto"))
        self.assertTrue(_confirm(clean_session().bars,20,1,R,"delay_false_break_veto"))
    def test_delayed_end_no_fake_fill(self):
        s=clean_session(event=259)
        for mode in MODES[-3:]:
            t,k=simulate(s,R,mode)
            self.assertFalse(t);self.assertEqual(k,{"no_next_bar":1})
    def test_conflict_and_gap_safety(self):
        s=clean_session(changes={21:{"open":48,"high":48.1,"low":47.9,"close":48}})
        t,_=simulate(s,R,"fixed_1r")
        self.assertLess(t[0].common_r,-1)
        s=replace(s,signals=s.signals+(Signal(s.bars[20].at,"SHORT"),))
        for mode in MODES:
            t,k=simulate(s,R,mode);self.assertEqual(k["conflict"],2);self.assertFalse(t)
    def test_missing_bar_fails_closed(self):
        s=clean_session()
        with self.assertRaises(ValueError):simulate(replace(s,bars=s.bars[:-1]),R,"fixed_1r")
    def test_all_signals_accounted_and_skips_in_denominator(self):
        s=clean_session(changes={20:{"open":50.4,"high":50.5,"low":50.35,"close":50.4}})
        m,_=evaluate([s],R,[s.bars[0].at.date()],"fixed_chase")
        self.assertEqual(m["signals"],1);self.assertEqual(m["trades"],0)
        self.assertEqual(m["common_r_per_signal"],0.)
        self.assertIsNone(m["common_r_per_trade"])
    def test_three_splits_frozen_and_suffix_independent(self):
        s,l=fixtures(25)
        a=cycle(s,R,holdout=5,final_days=5,source="synthetic_fixture",regimes=l)
        b=cycle(s[:-10]+[replace(x,signals=()) for x in s[-10:]],R,holdout=5,final_days=5,
                source="synthetic_fixture",regimes=l)
        self.assertEqual(a["frozen_candidate"],b["frozen_candidate"])
        self.assertEqual(a["exploration"],b["exploration"])
        self.assertEqual(a["split_days"],[15,5,5]);self.assertFalse(a["numeric_screen_passed"])
        self.assertFalse(a["deploy_allowed"]);self.assertEqual(a["status"],"FIXTURE_ONLY")
    def test_full_new_fixture_never_permits_release(self):
        s,l=fixtures()
        r=cycle(s,R,holdout=24,final_days=24,source="synthetic_fixture",regimes=l)
        self.assertEqual(r["sessions"],84);self.assertEqual(r["split_days"],[36,24,24])
        self.assertFalse(r["deploy_allowed"]);self.assertEqual(r["status"],"FIXTURE_ONLY")
        self.assertEqual(r["abstain_reference_r"],0.0)
        self.assertFalse(r["discovery_positive"]);self.assertFalse(r["numeric_screen_passed"])
        for m in r["exploration"].values():
            self.assertEqual(m["signals"],m["trades"]+sum(m["skips"].values()))
    def test_unverified_real_data_with_small_sample_never_promoted(self):
        s,_=fixtures(15)
        r=cycle(s,R,holdout=4,final_days=4,source="authorized_local_unverified")
        self.assertEqual(r["status"],"NO_PROMOTION");self.assertFalse(r["numeric_screen_passed"])

if __name__=="__main__":unittest.main()

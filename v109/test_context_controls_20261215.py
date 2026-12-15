import unittest
from copy import deepcopy
from datetime import timedelta
from v109.etf_time_of_day_fixture import morning_observations,completed_session_comparison
from v109.extended_patterns import ExtraRules,study_extra,EXTRA_PATHS
from v109.final_patterns import FinalRules,final_patterns,sector_snapshots,FINAL_PATHS
from v109.independent_m1_research import build_snapshot
from v109.smc_ob_study import study
from v109.test_smc_ob_study import fixture,at
from v109.test_extended_research import candles

class ContextControls(unittest.TestCase):
    def test_relative_common_market_move_negative_control(self):
        rules=ExtraRules(2,.015,4,.01)
        for direction,prices in [('LONG',[100,100,100,103]),('SHORT',[100,100,100,97])]:
            stock=candles(prices)
            self.assertIn((direction,EXTRA_PATHS[0]),study_extra(stock,candles([100]*4),at(4),rules)['hypotheses'])
            self.assertNotIn((direction,EXTRA_PATHS[0]),study_extra(stock,deepcopy(stock),at(4),rules)['hypotheses'])
    def test_sector_tie_and_stock_disagreement_controls(self):
        r=FinalRules(4,.25,.3,2)
        s={'fixture-a':candles([100,100,100,105]),'fixture-b':candles([100,100,100,101]),'fixture-c':candles([100]*4)}
        def hit(stock,context):
            return ('LONG',FINAL_PATHS[1]) in final_patterns(build_snapshot(stock,at(4)),sector_snapshots(context,at(4)),'fixture-a',r)
        self.assertTrue(hit(candles([100,100,100,102]),s))
        self.assertFalse(hit(candles([100,100,100,98]),s))
        self.assertFalse(hit(candles([100,100,100,102]),{**s,'fixture-c':s['fixture-a']}))
    def test_smc_daily_confirmation_and_future_bar_control(self):
        for side in ('LONG','SHORT'):
            p,d=fixture(side)
            self.assertEqual(study(p,d,at(145))['smc_event']['side'],side)
            flat=deepcopy(d);flat['data'][1]={**flat['data'][0],'date':d['data'][1]['date']}
            self.assertIsNone(study(p,flat,at(145))['smc_event'])
            self.assertIsNone(study(p,d,at(144))['smc_event'])
    def test_etf_morning_outcome_separation(self):
        p=candles([100]*30+[102]*30+[101]*30+[101]*150+[104]*30)
        self.assertIsNone(morning_observations(p,at(59))['returns']['2'])
        self.assertIsNone(morning_observations(p,at(60))['returns']['3'])
        a=morning_observations(p,at(90))
        self.assertAlmostEqual(a['returns']['2'],.02)
        self.assertLess(a['returns']['3'],0)
        q=deepcopy(p);q['data'][-1].update(open=95,high=96,low=94,close=95)
        self.assertEqual(morning_observations(q,at(90)),a)
        self.assertIsNone(completed_session_comparison(p,at(269))['last_half_hour_return'])
        x=completed_session_comparison(p,at(270))
        y=completed_session_comparison(q,at(270))
        self.assertEqual(x['sign_agreement'],{'2':True,'3':False})
        self.assertEqual(y['sign_agreement'],{'2':False,'3':True})
        self.assertFalse(x['push_allowed'] or x['place_order'] or x['deploy_allowed'] or x['performance_measured'])
    def test_etf_invalid_or_real_input_rejected(self):
        p=candles([100]*90)
        p['sample']=False
        with self.assertRaises(ValueError):morning_observations(p,at(90))
        p=candles([100]*90);del p['data'][10]
        with self.assertRaises(ValueError):morning_observations(p,at(90))
    def test_etf_neutral_not_counted_as_success(self):
        p=candles([100]*270)
        self.assertEqual(completed_session_comparison(p,at(270))['sign_agreement'],{'2':None,'3':None})

if __name__=='__main__':unittest.main()

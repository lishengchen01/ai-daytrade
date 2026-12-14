import unittest
from research_feedback import operational_review,adoption_review,daily_review,etf_review,independent_review,replay_episode_fixture
from v109_research import normalize,now

class Feedback(unittest.TestCase):
    def test_actual_installed_scanner_version(self):
        raw={'version':'V1.09.0-shadow','checked_at':now().isoformat(),'status':'blocked_or_overrun','coverage_mode':'m1_trial','m1_block_reason':'late_response','bars_missing_internal':2,'symbol':'SECRET','api_key':'SECRET'}
        r=normalize(raw)
        self.assertEqual(r['version'],raw['version'])
        self.assertEqual(r['diagnostics'],{'bars_missing_internal':2})
        self.assertNotIn('SECRET',str(r))
        self.assertIsNone(normalize({**raw,'version':'unknown'}))
    def test_denominator_and_version_split(self):
        base={'version':'V1.09.0-shadow','coverage_mode':'m1_trial'}
        rows=[{**base,'status':s} for s in ('completed','completed','blocked_or_overrun','warmup_or_cooldown')]
        rows += [{**base,'status':'completed','coverage_mode':'original_5'},{**base,'version':'V1.08.2-shadow','status':'completed'}]
        r=operational_review(rows)
        n=r['by_scanner_version']['V1.09.0-shadow']
        self.assertEqual(n['completion_rate'],2/3)
        self.assertEqual(n['recorded_rounds'],4)
        self.assertFalse(r['market_coverage_measured'])
        self.assertEqual(n['event_counts']['qualified_count']['known_rows'],0)
    def test_no_automatic_deploy(self):
        self.assertEqual(adoption_review('A',{})['status'],'blocked')
        self.assertEqual(adoption_review('B',{})['status'],'research_only')
        a=adoption_review('A',dict.fromkeys(('reproduced','regression_passed','privacy_review','rollback_plan'),True))
        self.assertEqual(a['status'],'eligible_for_manual_review')
        self.assertFalse(a['deploy_allowed'])
        self.assertIn('owner_approval',adoption_review('C',{})['missing'])
    def test_etf_observation_unknown_and_valid(self):
        self.assertEqual(etf_review([])['state'],'no_observed_rounds')
        self.assertEqual(etf_review([{}])['state'],'unknown')
        self.assertIsNone(etf_review([{}])['counts']['calls']['total'])
        self.assertEqual(etf_review([{'etf_observation_enabled':False}])['state'],'disabled')
        row=normalize({'version':'V1.09.0-shadow','checked_at':now().isoformat(),
            'status':'completed','coverage_mode':'m1_trial','etf_observation_enabled':True,
            'etf_observation_calls':2,'etf_observation_valid':1,'etf_observation_invalid':1,
            'symbol':'PRIVATE','direction':'PRIVATE'})
        self.assertTrue(row['etf_observation_enabled'])
        self.assertNotIn('PRIVATE',str(row))
        r=etf_review([row])
        self.assertEqual(r['state'],'valid_observation_confirmed')
        self.assertEqual(r['counts']['valid']['total'],1)
        self.assertFalse(r['both_products_verified'])
        self.assertFalse(r['phone_transport_verified'])
    def test_independent_path_sparse_counts(self):
        p='opening_range_breakout'
        def row(diag):
            return {'observation_enabled':True,'diagnostics':diag}
        a=independent_review([row({'independent_evaluated_'+p:1,'independent_hit_'+p:1,'independent_candidates':1}),
                              row({'independent_evaluated_'+p:1,'independent_candidates':0}),row({})])
        self.assertEqual(a['paths'][p]['evaluated'],2)
        self.assertEqual(a['paths'][p]['hits'],1)
        self.assertEqual(a['paths'][p]['observed_hit_fraction'],.5)
        self.assertIsNone(a['paths']['bar_vwap_pullback']['observed_hit_fraction'])
        self.assertIsNone(a['counts']['valid']['total'])
        self.assertFalse(a['profitability_measured'] or a['push_allowed'])
    def test_fixture_missing_never_rearms(self):
        d='fixture-day'; k='fixture-key'
        events=[(d,k,i,x) for i,x in enumerate([True,True,None,True,False,True,True])]
        a=replay_episode_fixture(events)
        self.assertEqual((a['daily'],a['episode'],a['reentry'],a['unknown']),(1,2,1,1))
        self.assertFalse(a['deploy_allowed'])
        self.assertEqual(replay_episode_fixture([(d,k,0,True),(d,k,1,None),(d,k,2,True)])['episode'],1)
        with self.assertRaises(ValueError):
            replay_episode_fixture([(d,k,0,True),(d,k,0,False)])
    def test_new_session_and_independent_identity(self):
        a=replay_episode_fixture([('d1','a',0,True),('d1','b',0,True),('d2','a',0,True)])
        self.assertEqual((a['daily'],a['episode'],a['reentry']),(3,3,0))
    def test_early_day_observation_only_not_delivery_failure(self):
        day='2026-12-14'
        base={'checked_at':day+'T09:37:00+08:00','version':'V1.09.0-shadow',
              'coverage_mode':'m1_trial','qualified_count':0,'attempted_alerts':0,
              'notifications_sent':0,'observation_enabled':True}
        rows=[{**base,'status':'completed','diagnostics':{'independent_valid':int(i<15),
                'independent_candidates':int(i<5)}} for i in range(26)]
        rows += [{**base,'status':'warmup_or_cooldown'} for _ in range(2)]
        r=daily_review(rows,day)
        self.assertEqual(r['operational_review']['by_scanner_version']['V1.09.0-shadow']['completion_rate'],1)
        self.assertEqual(r['independent_research']['counts']['valid']['total'],15)
        self.assertEqual(r['independent_research']['counts']['candidates']['total'],5)
        self.assertIn('no_qualified_signal_observed',r['findings'])
        self.assertFalse(r['device_receipt_verified'])
        self.assertFalse(r['independent_research']['push_allowed'])
    def test_missing_counters_remain_unknown(self):
        r=daily_review([{'checked_at':'2026-12-14T09:37:00+08:00','version':'V1.09.0-shadow','coverage_mode':'m1_trial','status':'completed'}],'2026-12-14')
        self.assertIn('incomplete_event_counters',r['findings'])
        self.assertNotIn('no_qualified_signal_observed',r['findings'])
if __name__=='__main__':unittest.main()

import unittest
from research_feedback import operational_review,adoption_review,daily_review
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
if __name__=='__main__':unittest.main()

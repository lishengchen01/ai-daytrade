import unittest
from v109 import r12_context_ablation as x
def sample(**kw):
    r={"symbol":"1101","side":"LONG","slot":"2026-12-21T09:44:00+08:00",
       "evidence":{k:True for k in x.SAFETY+x.CONTEXT},
       "paths":{k:k=="direct_breakout" for k in x.PATHS}}
    r.update(kw);return r
class Paired(unittest.TestCase):
    def test_same_events_per_mode(self):
        e=sample();e["evidence"]["sector_alignment"]=False
        r=x.summarize([e])
        self.assertEqual(r["counts"]["paired_safe_setup_events"],1)
        self.assertEqual(r["modes"]["strict_both"]["context_blocked_events"],1)
        self.assertEqual(r["modes"]["market_only"]["additional_vs_strict"],1)
        self.assertEqual(r["modes"]["context_descriptive"]["admitted_events"],1)
    def test_unknown_safety_never_bypassed(self):
        e=sample();e["evidence"]["price_limit_verified"]=None
        r=x.summarize([e])
        self.assertEqual(r["counts"]["unknown_safety_events"],1)
        self.assertFalse(any(m.get("admitted_events") for m in r["modes"].values()))
    def test_unknown_path_not_imputed(self):
        e=sample();e["paths"]["breakout_retest"]=None
        r=x.summarize([e])
        self.assertEqual(r["counts"]["path_evidence_incomplete"],1)
        self.assertFalse(any(r["modes"].values()))
    def test_unknown_context_explicit(self):
        e=sample();e["evidence"]["sector_alignment"]=None
        r=x.summarize([e])
        self.assertEqual(r["counts"]["context_unknown_events"],1)
        self.assertEqual(r["modes"]["strict_both"]["context_blocked_events"],1)
        self.assertEqual(r["modes"]["context_descriptive"]["admitted_events"],1)
    def test_family_dedup(self):
        e=sample();e["paths"]["breakout_retest"]=True
        r=x.summarize([e]);self.assertEqual(r["family_occurrences"]["breakout"],1)
        self.assertEqual(r["modes"]["strict_both"]["admitted_events"],1)
    def test_direction_conflict(self):
        r=x.summarize([sample(),sample(side="SHORT")])
        self.assertEqual(r["counts"]["direction_conflict_events"],2)
        self.assertFalse(any(r["modes"].values()))
    def test_duplicate_rejected(self):
        with self.assertRaises(ValueError):x.summarize([sample(),sample()])
    def test_aggregate_only_rejected(self):
        with self.assertRaises(ValueError):x.summarize([{"gate_counts":{}}])
    def test_no_performance_or_deployment(self):
        r=x.summarize([sample()])
        self.assertFalse(r["strategy_performance_measured"])
        self.assertFalse(r["deploy_allowed"])
        self.assertFalse(r["push_allowed"])
        self.assertNotIn("1101",str(r))

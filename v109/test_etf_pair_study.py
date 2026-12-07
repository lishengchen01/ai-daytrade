import unittest
from pathlib import Path
from v109.etf_pair_study import study_pair
from v109.test_extended_research import candles
from v109.test_smc_ob_study import at

def fixture(symbol,side):
    p=candles([100]*6+[104 if side=="LONG" else 96])
    p["symbol"]=symbol
    return p

class Pair(unittest.TestCase):
    def test_inverse_market_mapping_both_directions(self):
        for a,b,expected in (("LONG","SHORT","UP"),("SHORT","LONG","DOWN")):
            r=study_pair({"00631L":fixture("00631L",a),"00632R":fixture("00632R",b)},at(7))
            self.assertEqual(r["pair_context"],"ALIGNED")
            self.assertEqual(r["products"]["00631L"]["etf_bias"],a)
            self.assertEqual(r["products"]["00632R"]["etf_bias"],b)
            self.assertEqual({x["implied_market_exposure"] for x in r["products"].values()},{expected})
            self.assertFalse(r["push_allowed"] or r["place_order"] or r["pair_is_entry_gate"])
    def test_missing_and_invalid_independent(self):
        p=fixture("00631L","LONG")
        for bad in ({},{"00632R":{"sample":False,"symbol":"00632R"}}):
            r=study_pair({"00631L":p,**bad},at(7))
            self.assertEqual(r["products"]["00631L"]["etf_bias"],"LONG")
            self.assertEqual(r["products"]["00632R"]["etf_bias"],"UNKNOWN")
            self.assertEqual(r["pair_context"],"UNCONFIRMED")
    def test_divergent_not_gate(self):
        r=study_pair({s:fixture(s,"LONG") for s in ("00631L","00632R")},at(7))
        self.assertEqual(r["pair_context"],"DIVERGENT")
        self.assertFalse(r["pair_is_entry_gate"])
        self.assertEqual({x["etf_bias"] for x in r["products"].values()},{"LONG"})
    def test_no_future_and_no_real(self):
        p=fixture("00631L","LONG")
        self.assertEqual(study_pair({"00631L":p},at(6))["products"]["00631L"]["status"],"insufficient_closed_bars")
        p["sample"]=False
        self.assertEqual(study_pair({"00631L":p},at(7))["products"]["00631L"]["status"],"invalid_data")
        with self.assertRaises(ValueError):study_pair({"2330":p},at(7))
    def test_candidate_ui_labels_and_disconnected_state(self):
        s=(Path(__file__).resolve().parents[1]/"index.html").read_text(encoding="utf-8")
        self.assertEqual(s.count('id="etf-pair"'),1)
        panel=s.split('id="etf-pair"',1)[1].split('</section>',1)[0]
        for word in ("00631L","00632R","待接通","尚未開放推播"):
            self.assertIn(word,panel)
        self.assertNotIn("<script",panel)
        self.assertNotIn("<button",panel)
    def test_separate_pages_preserve_home_controls(self):
        s=(Path(__file__).resolve().parents[1]/"index.html").read_text(encoding="utf-8")
        home=s.split('<main id="page-home"',1)[1].split('</main>',1)[0]
        etf=s.split('<main id="page-etf"',1)[1].split('</main>',1)[0]
        self.assertIn('hidden>',etf)
        self.assertNotIn('id="etf-pair"',home)
        for id_ in ("intraday-selection","plan-preview","yuanta-assistant","push1071","system-health"):
            self.assertIn('id="'+id_+'"',home)
            self.assertNotIn('id="'+id_+'"',etf)
        self.assertIn('id="etf-pair"',etf)
        self.assertIn('aria-controls="page-home" aria-pressed="true"',s)
        self.assertIn('aria-controls="page-etf" aria-pressed="false"',s)
if __name__=="__main__":unittest.main()

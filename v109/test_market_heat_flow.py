import unittest
from copy import deepcopy
from dataclasses import replace
from datetime import timedelta

from v109.market_heat_flow import (PATHS, Rules, evaluate, rank_heat, replay, forward_report)
from v109.shared_replay import Assumptions, replay as old_replay
from v109.test_extended_research import candles
from v109.test_nine_path_robustness import context
from v109.test_smc_ob_study import at, fixture

SYMBOL = "fixture-a"
RULES = Rules(.0002, 2, .025, .15, .15)
COST = Assumptions(.01, 2, 4, 10, 10, 1000)

def meta(symbol=SYMBOL, ref_multiplier=1):
    return {"sample": True, "symbol": symbol, "session_date": "2026-12-04",
            "available_at": "2026-12-03T17:00:00+08:00",
            "shares_outstanding": 100000, "previous_close": 100, "volume_unit": "shares",
            "reference_sessions": [{"date": "2026-12-03",
                 "available_at": "2026-12-03T17:00:00+08:00",
                 "cumulative_turnover": [n*.000025*ref_multiplier for n in range(1,271)]}]}

def warrant(**kw):
    return {"sample": True, "symbol": SYMBOL, "as_of": at(3).isoformat(),
            "published_at": at(3).isoformat(), "observed_at": at(3).isoformat(),
            "scope": "investor_only_excluding_dealer", "call_net_value": 60,
            "put_net_value": 10, "total_traded_value":100, **kw}

def overnight(**kw):
    return {"sample": True, "symbol": SYMBOL, "as_of": "2026-12-03T13:30:00+08:00",
            "published_at": "2026-12-03T16:10:00+08:00", "observed_at": "2026-12-03T16:10:00+08:00",
            "scope": "prior_session_concentration_proxy", "net_buy_share_of_volume": .25, **kw}

def long_fixture():
    return candles([100,100,100,104,106,108,107,106])

def short_fixture():
    return candles([100,100,100,96,94,92,93,94])

class MarketHeatFlow(unittest.TestCase):
    def run_study(self, payload=None, **kw):
        return evaluate(payload or long_fixture(), SYMBOL, at(4), RULES, **kw)

    def test_hot_independent_and_both_sides(self):
        for payload, side in ((long_fixture(),"LONG"),(short_fixture(),"SHORT")):
            r=self.run_study(payload,meta=meta())
            self.assertEqual(r["hypotheses"],((side,PATHS[0]),))
            self.assertAlmostEqual(r["heat"]["relative_turnover"],4)
            self.assertFalse(r["push_allowed"] or r["place_order"] or r["performance_measured"])
        self.assertEqual(self.run_study(meta=meta(ref_multiplier=4))["hypotheses"],())
        self.assertIsNone(self.run_study()["heat"])

    def test_amplitude_and_direction_controls(self):
        p=candles([100,100,100,101.1])
        for row in p["data"]:
            row.update(high=row["close"]+.05,low=row["close"]-.05)
        r=self.run_study(p,meta=meta())
        self.assertEqual(r["control_direction"],"LONG")
        self.assertFalse(r["heat"]["hot"])
        self.assertEqual(r["hypotheses"],())
        r=self.run_study(candles([100]*4),meta=meta())
        self.assertIsNone(r["control_direction"])

    def test_same_minute_and_rank_missing(self):
        p=long_fixture()
        result=rank_heat({"fixture-a":(p,meta()),"fixture-b":(p,meta("fixture-b",2)),
                          "fixture-c":(p,None)},at(4),RULES)
        self.assertEqual([x["symbol"] for x in result["ranked"]],["fixture-a","fixture-b"])
        self.assertEqual(result["missing"],["fixture-c"])
        before=self.run_study(meta=meta())
        too_late=meta()
        too_late["reference_sessions"][0]["available_at"]=at(5).isoformat()
        self.assertIsNone(self.run_study(meta=too_late)["heat"])
        # Changing only future minute including the final close cannot change prior decisions.
        p["data"][4].update(open=200,high=201,low=199,close=200,volume=500000)
        self.assertEqual(self.run_study(p,meta=meta()),before)

    def test_warrant_scope_call_put_and_price_confirmation(self):
        positive=self.run_study(warrant_rows=[warrant()])
        self.assertEqual(positive["hypotheses"],(("LONG",PATHS[1]),))
        for row in (warrant(call_net_value=10,put_net_value=60),
                    warrant(scope="dealer_hedge"),warrant(call_net_value=20,put_net_value=20)):
            self.assertEqual(self.run_study(warrant_rows=[row])["hypotheses"],())
        self.assertEqual(self.run_study(short_fixture(),warrant_rows=[warrant()])["hypotheses"],())
        self.assertEqual(self.run_study(meta=meta(),warrant_rows=[warrant()])["hypotheses"],
                         (("LONG",PATHS[0]),("LONG",PATHS[1])))

    def test_late_and_stale_warrant_no_peek(self):
        late=warrant(published_at=at(6).isoformat(),observed_at=at(7).isoformat())
        self.assertIsNone(self.run_study(warrant_rows=[late])["warrant_pressure"])
        self.assertIsNone(evaluate(long_fixture(),SYMBOL,at(8),replace(RULES,flow_max_age_min=3),
                                  warrant_rows=[warrant()])["warrant_pressure"])
        self.assertEqual(self.run_study(meta=meta(),warrant_rows=[late])["hypotheses"],(("LONG",PATHS[0]),))

    def test_prior_concentration_needs_weakness_and_availability(self):
        self.assertEqual(self.run_study(short_fixture(),overnight=overnight())["hypotheses"],
                         (("SHORT",PATHS[2]),))
        self.assertEqual(self.run_study(overnight=overnight())["hypotheses"],())
        self.assertEqual(self.run_study(short_fixture(),overnight=overnight(net_buy_share_of_volume=.05))["hypotheses"],())
        late=overnight(observed_at=at(5).isoformat(),published_at=at(5).isoformat())
        self.assertIsNone(self.run_study(short_fixture(),overnight=late)["prior_concentration_proxy"])
        # No dependency on heat or warrant availability.
        self.assertEqual(self.run_study(short_fixture(),meta=None,warrant_rows=None,
                                       overnight=overnight())["hypotheses"],(("SHORT",PATHS[2]),))

    def test_invalid_inputs_rejected(self):
        for row in (warrant(sample=False),warrant(call_net_value=100,put_net_value=100),
                    warrant(observed_at=at(1).isoformat())):
            with self.assertRaises(ValueError):self.run_study(warrant_rows=[row])
        with self.assertRaises(ValueError):self.run_study(warrant_rows=[warrant(),warrant()])
        with self.assertRaises(ValueError):self.run_study(meta={**meta(),"volume_unit":"lots"})
        with self.assertRaises(ValueError):evaluate({**long_fixture(),"sample":False},SYMBOL,at(4),RULES)
        with self.assertRaises(ValueError):evaluate(long_fixture(),"2330",at(4),RULES)

    def test_replay_original_nine_is_unchanged_and_new_costs(self):
        p,d=fixture();ctx=context(146)
        r=replay(p,d,SYMBOL,at(146),COST,RULES,existing_context=ctx)
        self.assertEqual(r["old_path_count"],9)
        self.assertEqual(r["old_combined"],old_replay(p,d,at(146),COST,**ctx)["combined"])
        self.assertEqual(r["old_plus_new"],r["old_combined"])
        self.assertEqual(r["available_decisions"],dict.fromkeys(PATHS,0))
        self.assertTrue(all(x["trades"]==0 for x in r["new_paths"].values()))
        p=long_fixture()
        params=dict(meta=meta(),warrant_rows=[warrant()],existing_context=context(8))
        r=replay(p,d,SYMBOL,at(8),COST,RULES,**params)
        higher=replay(p,d,SYMBOL,at(8),replace(COST,entry_bps=30,exit_bps=30),RULES,**params)
        for path in PATHS[:2]:
            a,b=r["new_paths"][path],higher["new_paths"][path]
            self.assertGreater(a["trades"],0)
            self.assertEqual(a["trades"],b["trades"])
            self.assertGreater(a["net"],b["net"])
            self.assertGreater(r["matched_controls"][path]["trades"],0)
        self.assertFalse(r["deploy_allowed"] or r["performance_measured"])

    def test_frozen_forward(self):
        p,d=fixture()
        old=deepcopy(long_fixture())
        for row in old["data"]:
            row["date"]=(at(0)-timedelta(days=1)+timedelta(minutes=old["data"].index(row))).isoformat()
        prior_daily={"sample":True,"data":[{**d["data"][0],"date":"2026-12-01"},
                                          {**d["data"][1],"date":"2026-12-02"}]}
        sessions=[dict(payload=old,daily=prior_daily,symbol=SYMBOL,end=at(8)-timedelta(days=1)),
                  dict(payload=long_fixture(),daily=d,symbol=SYMBOL,end=at(8),meta=meta(),warrant_rows=[warrant()])]
        report=forward_report(sessions,COST,RULES,train_size=1,test_size=1)
        self.assertEqual(report["folds"][0]["train_dates"],["2026-12-03"])
        self.assertEqual(report["folds"][0]["held_out"][0]["date"],"2026-12-04")
        self.assertFalse(report["performance_measured"] or report["optimization_performed"])
        with self.assertRaises(ValueError):forward_report(sessions[::-1],COST,RULES,train_size=1,test_size=1)

if __name__=="__main__":unittest.main()

"""Synthetic structural plan research. No live prices, orders or approvals."""
from dataclasses import dataclass, replace
from v109.integration_lab.risk_preview import Fixture, preview, synthetic_fixture, LOT

@dataclass(frozen=True)
class Structure:
    pivot: int
    structure_stop: int
    grid: int
    lower_limit: int
    upper_limit: int

def blocked(reason):
    return dict(mode="synthetic-only", status=reason, research_lots=0,
                approved_lots=0, order_allowed=False)

def build_plan(direction, structure, account):
    if direction not in ("long","short") or not isinstance(structure, Structure) or not isinstance(account,Fixture):
        return blocked("invalid_structure")
    if account.fixture_only is not True or account.direction != direction:
        return blocked("invalid_fixture")
    p,s,g,lower,upper=(structure.pivot,structure.structure_stop,structure.grid,structure.lower_limit,structure.upper_limit)
    if any(type(x) is not int or not 0<x<=10**9 for x in (p,s,g,lower,upper)):
        return blocked("invalid_structure")
    if any(x%g for x in (p,s,lower,upper)) or not lower<=p<=upper or not lower<=s<=upper:
        return blocked("invalid_grid_or_limits")
    sign=1 if direction=="long" else -1
    if sign*(p-s)<=0:
        return blocked("invalid_structure")
    chase=(p//200)//g*g  # floor 0.5% to synthetic grid
    lo,hi=(p,p+chase) if sign==1 else (p-chase,p)
    worst=hi if sign==1 else lo
    stop=s-sign*g
    distance=sign*(worst-stop)
    tp1=worst+sign*2*distance
    tp2=worst+sign*3*distance
    if distance<=0 or not all(lower<=x<=upper for x in (lo,hi,stop,tp1,tp2)):
        return blocked("outside_synthetic_limits")
    if (hi-lo)//g>100:
        return blocked("grid_work_bound")
    # Check all allowed entry ticks, including worse notional and cost edge.
    fixtures=[replace(account,entry=e,stop=stop,tp1=tp1,tp2=tp2) for e in range(lo,hi+1,g)]
    results=[preview(f) for f in fixtures]
    if any(r["status"]!="research_preview" for r in results):
        return blocked("risk_or_account_blocked")
    lots=min(r["research_lots"] for r in results)
    # Compare metrics at the same lot count, not mixed position sizes.
    checked=[]
    for f in fixtures:
        per_lot=max(f.entry+(sign*f.slippage_per_share),f.entry)*LOT
        r=preview(replace(f,available_broker_notional=min(f.available_broker_notional,per_lot*lots)))
        if r["status"]!="research_preview" or r["research_lots"]!=lots:
            return blocked("common_quantity_blocked")
        checked.append(r)
    risk=max(r["risk_cents"] for r in checked)
    gain=min(r["net_tp2_cents"] for r in checked)
    exposure=max(r["exposure_cents"] for r in checked)
    if risk<=0 or gain<2*risk:
        return blocked("conservative_rr_blocked")
    return dict(mode="synthetic-only",status="research_preview",direction=direction,
                entry_low_cents=lo,entry_high_cents=hi,limit_cents=worst,stop_cents=stop,
                tp1_cents=tp1,tp2_cents=tp2,research_lots=lots,approved_lots=0,
                order_allowed=False,exposure_cents=exposure,risk_cents=risk,
                net_tp2_cents=gain,net_rr_numerator=gain,net_rr_denominator=risk)

def candidate_preview(candidate, account_available=True):
    # No prices or account data originate from a request. Fixed lab inputs only.
    direction={"LONG_CONDITIONS":"long","SHORT_CONDITIONS":"short"}.get(candidate.get("direction"))
    if direction is None:
        return blocked("invalid_fixture")
    account=replace(synthetic_fixture(),direction=direction,account_verified=account_available)
    structure=Structure(5000,4900 if direction=="long" else 5100,10,4000,6000)
    return dict(build_plan(direction,structure,account),
                signal_id=candidate["signalId"],expires_at=candidate["expiresAt"])

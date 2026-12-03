"""Synthetic research arithmetic only. No real account or executable order."""
from dataclasses import dataclass, fields
from fractions import Fraction

# Prices and cash in integer cents (NTD); rates in integer parts per million.
LOT = 1000
SINGLE = 20_000_000
TOTAL = 60_000_000
NOMINAL = 100_000_000
TRADE_RISK = 200_000
DAY_RISK = 500_000

@dataclass(frozen=True)
class Fixture:
    direction: str
    entry: int
    stop: int
    tp1: int
    tp2: int
    available_cash: int
    available_broker_notional: int
    used_notional: int
    symbol_notional: int
    exposure: int
    occupied_symbols: int
    realized_loss: int
    reserved_risk: int
    commission_ppm: int
    sell_tax_ppm: int
    min_commission: int
    slippage_per_share: int
    account_verified: bool = False
    account_fresh: bool = False
    eligibility_verified: bool = False
    price_grid_verified: bool = False
    fixture_only: bool = True

def ceil_rate(value, rate):
    return (value * rate + 999999)//1000000

def preview(f):
    def blocked(reason):
        return dict(mode="synthetic-only",status=reason,research_lots=0,
                    approved_lots=0,order_allowed=False)
    if not isinstance(f,Fixture) or f.fixture_only is not True:
        return blocked("invalid_fixture")
    if any(getattr(f,k) is not True for k in ("account_verified","account_fresh","eligibility_verified","price_grid_verified")):
        return blocked("missing_verified_fixture")
    if f.direction not in ("long","short"):
        return blocked("invalid_direction")
    skip={"direction","account_verified","account_fresh","eligibility_verified","price_grid_verified","fixture_only"}
    if any(type(getattr(f,k.name)) is not int or not 0<=getattr(f,k.name)<=10**12 for k in fields(f) if k.name not in skip):
        return blocked("invalid_number")
    if min(f.entry,f.stop,f.tp1,f.tp2)<=0 or max(f.commission_ppm,f.sell_tax_ppm)>1000000:
        return blocked("invalid_price_or_cost")
    if f.direction=="long":
        geometry=f.stop<f.entry<f.tp1<f.tp2
    else:
        geometry=f.tp2<f.tp1<f.entry<f.stop
    if not geometry:
        return blocked("invalid_price_order")
    if abs(f.entry-f.stop)*20>f.entry:
        return blocked("research_stop_distance")
    if f.symbol_notional>f.exposure or f.exposure>f.used_notional:
        return blocked("inconsistent_exposure")
    if f.occupied_symbols>=3 and not f.symbol_notional:
        return blocked("symbol_limit")
    if f.occupied_symbols>3 or (f.symbol_notional and not f.occupied_symbols):
        return blocked("inconsistent_symbol_count")
    # Model adverse fills on both legs, including explicit synthetic costs.
    sign=1 if f.direction=="long" else -1
    entry=f.entry+sign*f.slippage_per_share
    stop=f.stop-sign*f.slippage_per_share
    target=f.tp2-sign*f.slippage_per_share
    if min(entry,stop,target)<=0:
        return blocked("invalid_adverse_fill")
    def cost(exit_price,shares):
        a,b=entry*shares,exit_price*shares
        sold=b if sign==1 else a
        return max(f.min_commission,ceil_rate(a,f.commission_ppm))+max(f.min_commission,ceil_rate(b,f.commission_ppm))+ceil_rate(sold,f.sell_tax_ppm)
    # Full notional cash reserve, even on synthetic shorts, deliberately conservative.
    per_lot=max(entry,f.entry)*LOT
    room=min(SINGLE-f.symbol_notional,TOTAL-f.exposure,NOMINAL-f.used_notional,f.available_broker_notional,f.available_cash)
    count=max(0,room//per_lot)
    # Explicit upper bound keeps enumeration finite for unrealistic fixtures.
    if count>200:
        return blocked("fixture_quantity_bound")
    daily=DAY_RISK-f.realized_loss-f.reserved_risk
    for lots in range(count,0,-1):
        shares=lots*LOT
        risk=sign*(entry-stop)*shares+cost(stop,shares)
        gain=sign*(target-entry)*shares-cost(target,shares)
        if 0<risk<=min(TRADE_RISK,daily) and gain>=2*risk and per_lot*lots+cost(stop,shares)<=f.available_cash:
            rr=Fraction(gain,risk)
            return dict(mode="synthetic-only",status="research_preview",research_lots=lots,
                        approved_lots=0,order_allowed=False,entry_cents=f.entry,
                        stop_cents=f.stop,tp1_cents=f.tp1,tp2_cents=f.tp2,
                        exposure_cents=per_lot*lots,risk_cents=risk,net_tp2_cents=gain,
                        net_rr_numerator=rr.numerator,net_rr_denominator=rr.denominator)
    return blocked("risk_or_capacity_blocked")

def synthetic_fixture():
    # Not a listed security or live price; arbitrary synthetic fixture.
    return Fixture("long",5000,4900,5200,5350,30_000_000,30_000_000,0,0,0,0,0,0,1425,1500,2000,1,
                   True,True,True,True,True)

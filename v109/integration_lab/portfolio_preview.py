"""Synthetic portfolio allocation rehearsal, no broker, persistence or push.
Reuses reviewed single-plan arithmetic. Sequential reservations are local to
one fixture batch, never an order, real-account balance or approved quantity.
All money in NTD cents and fees in ppm, as in risk_preview.
"""
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from v109.integration_lab.risk_preview import Fixture, preview, LOT, SINGLE, TOTAL, NOMINAL, DAY_RISK, ceil_rate

@dataclass(frozen=True)
class Occupancy:
    symbol: str
    notional: int  # conservative open + pending exposure
    risk: int      # remaining reserved risk incl costs
    cash_hold: int

@dataclass(frozen=True)
class Portfolio:
    observed_at: datetime
    cash_before_holds: int
    broker_room_before_holds: int
    used_notional: int
    realized_loss: int
    positions: tuple
    source_complete: bool=False
    fixture_only: bool=True

@dataclass(frozen=True)
class Idea:
    symbol: str
    issued_at: datetime
    plan: Fixture

def _amount(n):return type(n) is int and 0<=n<=10**12
def _symbol(s):return isinstance(s,str) and s.startswith("fixture-") and 8<len(s)<=32 and s[8:].isalnum()
def _fresh(stamp,now):
    return (isinstance(stamp,datetime) and stamp.tzinfo is not None
            and isinstance(now,datetime) and now.tzinfo is not None
            and timedelta(0)<=now-stamp<=timedelta(seconds=90))
def _blocked(reason):
    return {"mode":"synthetic-only","status":reason,"research_lots":0,"approved_lots":0,"order_allowed":False}

def allocate(account,ideas,now):
    def fail(reason):
        return {"mode":"synthetic-only","status":reason,"items":(),"approved_lots":0,"order_allowed":False}
    if (not isinstance(account,Portfolio) or account.fixture_only is not True or account.source_complete is not True
        or not _fresh(account.observed_at,now) or not isinstance(account.positions,tuple)
        or not isinstance(ideas,tuple) or len(ideas)>20):
        return fail("missing_fresh_complete_fixture")
    if not all(_amount(v) for v in (account.cash_before_holds,account.broker_room_before_holds,account.used_notional,account.realized_loss)):
        return fail("invalid_account")
    if len(account.positions)>3 or any(not isinstance(x,Occupancy) or not _symbol(x.symbol)
        or not all(_amount(v) for v in (x.notional,x.risk,x.cash_hold)) or not 0<x.notional<=SINGLE
        or x.cash_hold<x.notional for x in account.positions):
        return fail("invalid_occupancy")
    pos={x.symbol:x for x in account.positions}
    if len(pos)!=len(account.positions):return fail("duplicate_occupancy")
    exposure=sum(x.notional for x in pos.values())
    risk=sum(x.risk for x in pos.values())
    cash=account.cash_before_holds-sum(x.cash_hold for x in pos.values())
    broker=account.broker_room_before_holds-exposure
    used=account.used_notional
    if not exposure<=used<=NOMINAL or exposure>TOTAL or min(cash,broker)<0 or risk+account.realized_loss>DAY_RISK:
        return fail("account_limits_or_inconsistent")
    out=[];seen=set()
    for idea in ideas:
        if not isinstance(idea,Idea) or not _symbol(idea.symbol) or not isinstance(idea.plan,Fixture) or idea.plan.fixture_only is not True:
            out.append(_blocked("invalid_idea"));continue
        if idea.symbol in seen or idea.symbol in pos:
            out.append(_blocked("duplicate_or_existing_symbol"));continue
        seen.add(idea.symbol)
        if not _fresh(idea.issued_at,now):
            out.append(_blocked("expired_idea"));continue
        f=replace(idea.plan,available_cash=cash,available_broker_notional=broker,
                  used_notional=used,symbol_notional=0,exposure=exposure,
                  occupied_symbols=len(pos),realized_loss=account.realized_loss,reserved_risk=risk,
                  account_verified=True,account_fresh=True)
        r=preview(f)
        if r["status"]!="research_preview":
            out.append(_blocked(r["status"]));continue
        n=r["research_lots"]*LOT
        sign=1 if f.direction=="long" else -1
        entry=f.entry+sign*f.slippage_per_share
        stop=f.stop-sign*f.slippage_per_share
        a,b=entry*n,stop*n
        sold=b if sign==1 else a
        fees=max(f.min_commission,ceil_rate(a,f.commission_ppm))+max(f.min_commission,ceil_rate(b,f.commission_ppm))+ceil_rate(sold,f.sell_tax_ppm)
        hold=r["exposure_cents"]+fees
        if hold>cash or r["exposure_cents"]>broker:
            out.append(_blocked("reservation_capacity"));continue
        x=Occupancy(idea.symbol,r["exposure_cents"],r["risk_cents"],hold)
        pos[x.symbol]=x
        exposure+=x.notional;used+=x.notional;risk+=x.risk;cash-=hold;broker-=x.notional
        out.append({"mode":"synthetic-only","status":"research_reserved","research_lots":r["research_lots"],
                    "approved_lots":0,"order_allowed":False})
    return {"mode":"synthetic-only","status":"research_batch","items":tuple(out),"approved_lots":0,"order_allowed":False,
            "reserved_exposure_cents":exposure,"reserved_risk_cents":risk,"remaining_cash_cents":cash,
            "remaining_broker_cents":broker,"occupied_symbols":len(pos)}

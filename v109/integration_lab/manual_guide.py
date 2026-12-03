"""Synthetic manual-order education state machine. No broker integration."""
from dataclasses import dataclass
from datetime import datetime
from v108.signal_bridge import _verified_time

@dataclass(frozen=True)
class PositionFixture:
    signal_id: str
    direction: str
    checked_at: datetime
    filled_shares: int = 0
    open_shares: int = 0
    pending_entry_shares: int = 0
    reserved_exit_shares: int = 0
    existing_protection: bool = False
    verified: bool = True
    fixture_only: bool = True

def guide(plan, candidate, position, *, now):
    def result(state, **extra):
        return dict(mode="synthetic-only", state=state, approved_lots=0,
                    order_allowed=False, **extra)
    if not isinstance(position,PositionFixture) or position.fixture_only is not True or position.verified is not True:
        return result("position_unverified")
    if not isinstance(now,datetime) or now.tzinfo is None or not isinstance(position.checked_at,datetime) or position.checked_at.tzinfo is None:
        return result("position_unverified")
    age=(now-position.checked_at).total_seconds()
    if not 0<=age<=15:
        return result("position_unverified")
    if position.direction not in ("long","short") or type(position.existing_protection) is not bool:
        return result("position_unverified")
    nums=(position.filled_shares,position.open_shares,position.pending_entry_shares,position.reserved_exit_shares)
    if any(type(n) is not int or not 0<=n<=1000000 for n in nums):
        return result("position_unverified")
    if position.open_shares>position.filled_shares or position.reserved_exit_shares>position.open_shares:
        return result("position_unverified")
    # Existing exposure is independent of the 90-second entry lifetime.
    if position.existing_protection or position.reserved_exit_shares:
        return result("existing_protection_review")
    if position.pending_entry_shares:
        return result("pending_entry_review")
    if position.open_shares and position.open_shares%1000:
        return result("odd_lot_review")
    if position.filled_shares and not position.open_shares:
        return result("closed_position")
    if not isinstance(plan,dict) or plan.get("status")!="research_preview" or not isinstance(candidate,dict):
        return result("position_requires_review" if position.open_shares else "plan_unavailable")
    if (plan.get("mode")!="synthetic-only" or plan.get("approved_lots")!=0 or plan.get("order_allowed") is not False or
        plan.get("signal_id")!=candidate.get("signalId") or plan.get("expires_at")!=candidate.get("expiresAt") or
        position.signal_id!=candidate.get("signalId") or plan.get("direction")!=position.direction or
        candidate.get("direction")!=("LONG_CONDITIONS" if position.direction=="long" else "SHORT_CONDITIONS")):
        return result("position_unverified")
    expiry=_verified_time(candidate.get("expiresAt"))
    issued=_verified_time(candidate.get("issuedAt"))
    if expiry is None or issued is None or (expiry-issued).total_seconds()!=90 or not issued<=now<expiry:
        return result("position_requires_review" if position.open_shares else "plan_unavailable")
    lots=plan.get("research_lots")
    if type(lots) is not int or not 1<=lots<=200 or position.filled_shares>lots*1000:
        return result("position_unverified")
    if position.open_shares:
        if position.open_shares!=position.filled_shares:
            return result("position_requires_review") # partial exits need reconciliation
        return result("protection_example",direction=position.direction,
                      signal_id=position.signal_id,expires_at=candidate["expiresAt"],
                      fixture_shares=position.open_shares,fixture_lots=position.open_shares//1000,
                      exit_side="sell" if position.direction=="long" else "buy",
                      stop_relation="le" if position.direction=="long" else "ge",
                      profit_relation="ge" if position.direction=="long" else "le",
                      stop_reference_cents=plan["stop_cents"],
                      tp1_reference_cents=plan["tp1_cents"],tp2_reference_cents=plan["tp2_cents"])
    return result("entry_example",direction=position.direction,signal_id=position.signal_id,
                  expires_at=candidate["expiresAt"],entry_side="buy" if position.direction=="long" else "sell",
                  reference_limit_cents=plan["limit_cents"])

def scenario_guide(plan, candidates, scenario, now):
    c=candidates[0] if len(candidates)==1 else None
    sid=c["signalId"] if c else "synthetic-previous"
    direction="short" if scenario in ("qualified_short","filled_short") else "long"
    position=PositionFixture(sid,direction,now,
        filled_shares=1000 if scenario in ("filled_long","filled_short","existing_protection","position_expired") else 500 if scenario=="partial_fill" else 0,
        open_shares=1000 if scenario in ("filled_long","filled_short","existing_protection","position_expired") else 500 if scenario=="partial_fill" else 0,
        pending_entry_shares=1000 if scenario=="pending_entry" else 0,
        reserved_exit_shares=1000 if scenario=="existing_protection" else 0,
        existing_protection=scenario=="existing_protection",verified=scenario!="position_unverified")
    # No position information is returned for a blocked authorization/health scan.
    if scenario in ("authorization_blocked","data_blocked","scan_unavailable","outside"):
        return None
    return guide(plan,c,position,now=now)

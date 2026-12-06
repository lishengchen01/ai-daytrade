"""Explicit local Windows pilot; no background service or persisted data."""
import argparse,json,sys,time as clock
from datetime import date,datetime,time
from v1071.strategy import TW
from v1071.fugle import FugleClient
from v109.fugle_historical_pilot import pilot

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("symbol")
    p.add_argument("day",type=date.fromisoformat)
    p.add_argument("previous_day",type=date.fromisoformat)
    p.add_argument("--confirm-personal-session-and-equity",action="store_true")
    p.add_argument("--confirm-all-other-api-clients-stopped",action="store_true")
    a=p.parse_args()
    if sys.platform!="win32" or not a.confirm_personal_session_and_equity or not a.confirm_all_other_api_clients_stopped:
        print("BLOCKED: local Windows and explicit confirmations required")
        return 2
    now=datetime.now(TW)
    if now.weekday()<5 and time(8,30)<=now.time()<time(19):
        print("BLOCKED: run outside daytime market/API activity")
        return 2
    stage='imports'
    c=None
    try:
        from v108.shadow_loop import _WindowsSingleton,read_settings
        from v108.key_store import load_key
        # Same mutex as existing shadow loop; no concurrent local instance.
        # Other machines/clients cannot be verified, hence explicit attestation.
        stage='scanner_lock'
        with _WindowsSingleton():
            stage='private_settings'
            read_settings()
            stage='quota_cooldown'
            clock.sleep(60)
            now=datetime.now(TW)
            if now.weekday()<5 and time(8,30)<=now.time()<time(19):
                raise ValueError("window changed")
            stage='protected_key'
            c=FugleClient(key=load_key())
            stage='historical_query_or_validation'
            out=pilot(c,a.symbol,a.day,a.previous_day,now=now,
                      session_confirmed=True,ordinary_equity_confirmed=True)
            stage="report"
            print(json.dumps({**out,"requests":c.requests_made},indent=2))
            stage="scanner_lock_release"
        return 0
    except Exception as exc:
        # Never print response, request URL, key, symbol, or raw exception.
        print(json.dumps({"status":"BLOCKED","stage":stage,"error_type":type(exc).__name__,
                          "requests":c.requests_made if c is not None else 0,
                          "place_order":False,"push_allowed":False}))
        return 1

if __name__=="__main__":sys.exit(main())

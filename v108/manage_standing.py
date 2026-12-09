"""Local, explicit standing B-private authorization. No network, order, or renewal."""
import argparse
from datetime import datetime
from pathlib import Path
from v1071.strategy import TW
from v108.standing_authorization import NAME,REVISION,START,END
from v108.manage_private_alerts import status,verify_local_readiness,_atomic_write_private
from v108.shadow_loop import ROOT

def main():
    p=argparse.ArgumentParser(description="V1.09.0 local standing M1 authorization")
    p.add_argument("action",choices=("enable","disable"))
    args=p.parse_args()
    dest=ROOT/NAME
    today=datetime.now(TW).date()
    if args.action=="disable":
        # Disabled marker prevents daily M1 fallback. Legacy five-minute scan
        # can still operate; use existing manage_private_alerts disable for all alerts.
        _atomic_write_private(dest,{"schema":"m1-standing-v1","enabled":False})
        print("Standing M1 disabled; legacy scan may remain active.")
        return 0
    if not START<=today<=END:
        print("Outside reviewed calendar; no authorization written.");return 1
    try:
        verify_local_readiness()
        if not status()["enabled"]:raise RuntimeError("Private owner notifications not enabled")
        if dest.exists():raise RuntimeError("Existing standing marker; do not overwrite automatically")
        print("B private alerts only; reviewed planned trading dates through",END.isoformat())
        print("No automatic orders. No renewal. 45 calls/60s and 90s expiry unchanged.")
        print("Unexpected exchange closures require manual pause.")
        if input("Approve standing B private alerts? Type ENABLE: ").strip()!="ENABLE":return 1
        _atomic_write_private(dest,{"schema":"m1-standing-v1","enabled":True,
            "start_date":today.isoformat(),"end_date":END.isoformat(),"profile":"B",
            "mode":"private-alerts","calendar_revision":REVISION,"owner_approved":True})
        print("Standing M1 authorization saved through",END.isoformat())
        return 0
    except Exception as exc:
        print("Standing authorization not enabled:",type(exc).__name__)
        return 1
if __name__=="__main__":raise SystemExit(main())

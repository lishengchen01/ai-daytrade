"""First feature only: authenticated synthetic snapshot over existing HTTPS.

No caller-supplied audit, live input, scanner hook, market API or actual symbol
display. Internal fixed fixture seeds only. Not a production service.
"""
import math
from datetime import datetime,timedelta
from v1071.strategy import TW
from v108.signal_bridge import REQUIRED_CHECKS
from v109.integration_lab.browser_auth_lab import BrowserLab
from v109.integration_lab.retention_gate import EphemeralCandidateGate

FIXTURES={"999998":("LONG_CONDITIONS","fixture_long"),
          "999999":("SHORT_CONDITIONS","fixture_short")}

class SelectionBrowserLab(BrowserLab):
    def __init__(self,pin,*,wall,clock):
        super().__init__(pin,clock=clock)
        self._wall=wall
        self._gate=EphemeralCandidateGate(wall=wall,monotonic=clock)
        self._grant=None
        self._healthy=False
        self._day=False
        self._fixture_deadline=None

    def approve_fixture(self):
        with self.lock:
            super().approve_fixture()
            self._grant=self._gate.authorize(retention_verified=True,private_read_verified=True)

    def revoke(self):
        with self.lock:
            super().revoke()
            self._grant=None
            self._gate.revoke()
            self._healthy=self._day=False
            self._fixture_deadline=None

    def seed_fixture(self,scenario):
        """Local test harness only: cannot pass an audit or arbitrary symbols."""
        with self.lock:
            if scenario not in ("both","empty","unavailable","data_blocked","outside"):
                raise ValueError("fixed fixture only")
            w=self._wall()
            if not isinstance(w,datetime) or w.tzinfo is None:
                self.revoke()
                raise ValueError("fixture clock")
            w=w.astimezone(TW)
            self._healthy=scenario!="data_blocked"
            self._day=scenario!="outside"
            signals=[dict(symbol=k,direction=v[0],at=(w-timedelta(seconds=10)).isoformat(),
                          sample=False,checks=dict.fromkeys(REQUIRED_CHECKS,True))
                     for k,v in FIXTURES.items()] if scenario=="both" else []
            # sample=False is a fixture to exercise the original validator,
            # never connected to scanner/push. Only fixture labels leave this class.
            start=self.clock()
            self._fixture_deadline=None
            state=self._gate.ingest(dict(status="api_error" if scenario=="unavailable" else "completed",
                        verified_signals=signals),epoch=self._grant,
                        trading_day_verified=self._day,data_health_verified=self._healthy)
            if state=="qualified_read_only" and math.isfinite(start):
                self._fixture_deadline=start+min(80,(w.replace(hour=13,minute=20,second=0,microsecond=0)-w).total_seconds())
            return state

    def read_finish(self,peer,direction,credential):
        with self.lock:
            super().read_finish(peer,direction,credential)
            self.check(peer)
            raw=self._gate.read(epoch=self._grant,owner_verified=True,read_allowed=True,
                trading_day_verified=self._day,data_health_verified=self._healthy,direction=direction)
            rows=[]
            remaining=0
            if raw["status"]=="qualified_read_only":
                w=self._wall().astimezone(TW)
                limits=[]
                for item in raw["candidates"]:
                    expected,label=FIXTURES[item["symbol"]]
                    if item["direction"]!=expected or item["order_allowed"] is not False or item["approved_lots"]!=0:
                        raise ValueError("nonfixture")
                    expiry=datetime.fromisoformat(item["expiresAt"])
                    end=min(expiry,w.replace(hour=13,minute=20,second=0,microsecond=0))
                    limits.append(math.floor((end-w).total_seconds()*1000))
                    rows.append(label)
                mono=self.clock()
                if self._fixture_deadline is None or not math.isfinite(mono):
                    limits.append(0)
                else:
                    limits.append(math.floor((self._fixture_deadline-mono)*1000))
                remaining=max(0,min(limits,default=0))
                if not remaining or remaining>90000:
                    rows=[];remaining=0
                    raw["status"]="scan_stale"
            self.check(peer)
            return dict(mode="synthetic-only",status=raw["status"],candidates=rows,
                        approved_lots=0,order_allowed=False,remaining_ms=remaining)

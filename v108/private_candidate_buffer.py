"""Offline candidate for owner-only, read-only latest scan results.
No HTTP route, no credential handling, no persistence, no broker or push calls.
A future transport MUST independently authenticate the sole device and
verify explicit licensing for on-demand private read and memory retention.
"""
from datetime import datetime, time
from threading import RLock
from v1071.strategy import TW
from v108.signal_bridge import prepare_private_push_payloads, _verified_time, MAX_AGE

ALLOWED = {"all", "long", "short"}


class PrivateCandidateBuffer:
    def __init__(self):
        self._lock = RLock()
        self._checked = None
        self._signals = ()
        self._state = "not_connected"

    def clear(self):
        with self._lock:
            self._checked, self._signals, self._state = None, (), "not_connected"

    def ingest(self, audit, *, now, retention_allowed=False,
               trading_day_verified=False, data_health_verified=False):
        """Call only from existing scanner after a verified audit; never scan."""
        with self._lock:
            self.clear()
            if retention_allowed is not True:
                return
            if not isinstance(now, datetime) or now.tzinfo is None:
                return
            now = now.astimezone(TW)
            self._checked = now
            if (trading_day_verified is not True or now.weekday() >= 5
                    or not time(9, 7) <= now.time() <= time(13, 20)):
                self._state = "outside_or_unverified_session"
                return
            if data_health_verified is not True:
                self._state = "data_blocked"
                return
            if not isinstance(audit, dict) or audit.get("status") != "completed":
                self._state = "scan_unavailable"
                return
            signals = audit.get("verified_signals")
            if not isinstance(signals, (tuple, list)):
                self._state = "scan_unavailable"
                return
            accepted = prepare_private_push_payloads(signals, now=now)
            # Never equate scanner failure or invalid candidate with zero opportunities.
            if signals and not accepted:
                self._state = "unverified_candidates"
                return
            self._signals = tuple({
                "symbol": x["symbol"], "direction": x["direction"],
                "signalId": x["signalId"], "issuedAt": x["issuedAt"],
            } for x in accepted)
            self._state = "completed"

    def read(self, *, now, direction="all", owner_verified=False,
             read_allowed=False, retention_allowed=False,
             trading_day_verified=False, data_health_verified=False):
        """Internal-only contract. Boolean grants MUST originate server-side.
        A caller-supplied JSON flag is never an authentication or license proof.
        """
        with self._lock:
            def result(status, items=()):
                return {"schema": "daytrade-private-read-candidate-v1",
                        "status": status, "candidates": list(items),
                        "order_allowed": False, "approved_lots": 0}
            if retention_allowed is not True:
                self.clear()
                return result("authorization_blocked")
            if owner_verified is not True or read_allowed is not True:
                return result("authorization_blocked")
            if direction not in ALLOWED:
                return result("invalid_direction")
            if not isinstance(now, datetime) or now.tzinfo is None:
                return result("clock_invalid")
            now = now.astimezone(TW)
            if (trading_day_verified is not True or now.weekday() >= 5
                    or not time(9, 7) <= now.time() <= time(13, 20)):
                self.clear()
                return result("outside_or_unverified_session")
            if data_health_verified is not True:
                self.clear()
                return result("data_blocked")
            if self._checked is None:
                return result("not_connected")
            age = now - self._checked
            if age.total_seconds() < 0 or age > MAX_AGE:
                self.clear()
                return result("scan_stale")
            if self._state != "completed":
                return result(self._state)
            alive = []
            for item in self._signals:
                t = _verified_time(item["issuedAt"])
                if t is not None and t.date() == now.date() and t <= now and now-t <= MAX_AGE:
                    alive.append(item)
            expired = bool(self._signals) and not alive
            self._signals = tuple(alive)
            if expired:
                self._state = "scan_stale"
                return result("scan_stale")
            filtered = []
            for item in alive:
                if direction != "all" and item["direction"] != (
                        "LONG_CONDITIONS" if direction == "long" else "SHORT_CONDITIONS"):
                    continue
                t = _verified_time(item["issuedAt"])
                filtered.append(dict(item, expiresAt=(t+MAX_AGE).isoformat(),
                                     approved_lots=0, order_allowed=False))
            return result("qualified_read_only" if filtered else "no_candidates", filtered)

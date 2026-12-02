"""Candidate memory-retention lifecycle; internal only, not an auth provider.

No network, disk, broker or live scanner wiring. A future trusted server
must independently verify owner device and separate license permissions.
"""
from datetime import datetime
import math
import threading
import time
from v1071.strategy import TW
from v108.signal_bridge import MAX_AGE, _verified_time
from v108.private_candidate_buffer import PrivateCandidateBuffer

def _timer(seconds, callback):
    t = threading.Timer(seconds, callback)
    t.daemon = True
    return t

def _result(status):
    return dict(schema="daytrade-private-read-candidate-v1", status=status,
                candidates=[], approved_lots=0, order_allowed=False)

class EphemeralCandidateGate:
    def __init__(self, *, wall=lambda:datetime.now(TW), monotonic=time.monotonic,
                 timer_factory=_timer):
        self._wall, self._mono, self._factory = wall, monotonic, timer_factory
        self._lock = threading.RLock()
        self._buffer = PrivateCandidateBuffer()
        self._epoch = None
        self._serial = 0
        self._timer = None
        self._start_wall = self._start_mono = None
        self._end_wall = self._end_mono = None
        self._state = "not_connected"
        self._closed = False

    def _clear(self, status):
        self._serial += 1
        t, self._timer = self._timer, None
        if t is not None:
            t.cancel()
        self._buffer.clear()
        self._start_wall = self._start_mono = None
        self._end_wall = self._end_mono = None
        self._state = status

    def authorize(self, *, retention_verified=False, private_read_verified=False):
        """Trusted in-process lifecycle hook, NOT authentication.

        Only independent verified server-side grants may call this.
        New epoch invalidates queued work and clears old data.
        """
        with self._lock:
            self._epoch = None
            self._clear("authorization_blocked")
            if self._closed or retention_verified is not True or private_read_verified is not True:
                return None
            self._epoch = object()
            self._state = "not_connected"
            return self._epoch

    def revoke(self):
        with self._lock:
            self._epoch = None
            self._clear("authorization_blocked")

    def close(self):
        with self._lock:
            self._closed = True
            self.revoke()

    def _clocks(self):
        w, m = self._wall(), self._mono()
        if not isinstance(w,datetime) or w.tzinfo is None or w.utcoffset() is None or not math.isfinite(m):
            raise ValueError("invalid clock")
        return w.astimezone(TW), m

    def _due(self, w, m):
        return (w < self._start_wall or m < self._start_mono or
                w >= self._end_wall or m >= self._end_mono)

    def _arm(self, seconds, serial):
        try:
            t = self._factory(seconds, lambda:self._expire(serial))
            self._timer = t
            t.start()
            return True
        except Exception:
            self._clear("retention_timer_failed")
            return False

    def _expire(self, serial):
        with self._lock:
            if serial != self._serial or self._end_mono is None:
                return
            try:
                w,m = self._clocks()
                if self._due(w,m):
                    self._clear("scan_stale")
                else:
                    self._arm(min(self._end_mono-m,(self._end_wall-w).total_seconds()),serial)
            except Exception:
                self._clear("clock_invalid")

    def ingest(self, audit, *, epoch, trading_day_verified=False, data_health_verified=False):
        """Use the existing scanner output only; never invoke a scan."""
        with self._lock:
            if self._closed or epoch is None or epoch is not self._epoch:
                return "authorization_blocked"
            self._clear("not_connected")
            try:
                w,m = self._clocks()
                grants=dict(retention_allowed=True,trading_day_verified=trading_day_verified,
                            data_health_verified=data_health_verified)
                self._buffer.ingest(audit,now=w,**grants)
                snapshot=self._buffer.read(now=w,owner_verified=True,read_allowed=True,**grants)
                self._state=snapshot["status"]
                if self._state not in ("qualified_read_only","no_candidates"):
                    status=self._state
                    self._clear(status)
                    return status
                # Conservative whole-snapshot eviction at the earliest original
                # signal expiry, scan freshness expiry or end of session.
                end=min(w+MAX_AGE,w.replace(hour=13,minute=20,second=0,microsecond=0))
                for item in snapshot["candidates"]:
                    expiry=_verified_time(item["expiresAt"])
                    if expiry is None:
                        raise ValueError("invalid expiry")
                    end=min(end,expiry)
                seconds=(end-w).total_seconds()
                if seconds<=0:
                    self._clear("scan_stale")
                    return self._state
                self._start_wall,self._start_mono=w,m
                self._end_wall,self._end_mono=end,m+seconds
                self._arm(seconds,self._serial)
                return self._state
            except Exception:
                self._clear("scan_unavailable")
                return self._state

    def read(self, *, epoch, owner_verified=False, read_allowed=False,
             trading_day_verified=False, data_health_verified=False, direction="all"):
        with self._lock:
            if (self._closed or epoch is None or epoch is not self._epoch or
                    owner_verified is not True or read_allowed is not True):
                return _result("authorization_blocked")
            if trading_day_verified is not True or data_health_verified is not True:
                self._clear("data_blocked" if trading_day_verified is True else "outside_or_unverified_session")
                return _result(self._state)
            if self._end_mono is None:
                return _result(self._state)
            try:
                w,m = self._clocks()
                if self._due(w,m):
                    self._clear("scan_stale")
                    return _result(self._state)
                return self._buffer.read(now=w,direction=direction,owner_verified=True,
                    read_allowed=True,retention_allowed=True,trading_day_verified=True,
                    data_health_verified=True)
            except Exception:
                self._clear("clock_invalid")
                return _result(self._state)

    def read_minimal(self, *, epoch, owner_verified=False, read_allowed=False,
                     trading_day_verified=False, data_health_verified=False,
                     direction="all"):
        """Internal private-read response candidate, no transport or license proof.

        Only the three proposed market-derived fields leave this boundary.
        All time calculations and the authorization epoch check share the
        retention lock. Never extend a deadline or turn an invalid scan into
        an empty successful response. Call only from trusted authenticated
        server code, not from caller-supplied authorization booleans.
        """
        with self._lock:
            def response(status, rows=(), remaining=0):
                return dict(schema="daytrade-selection-read-v1",status=status,
                    candidates=list(rows),remaining_ms=remaining,
                    approved_lots=0,order_allowed=False)
            snap=self.read(epoch=epoch,owner_verified=owner_verified,
                read_allowed=read_allowed,trading_day_verified=trading_day_verified,
                data_health_verified=data_health_verified,direction=direction)
            if snap["status"]!="qualified_read_only":
                return response(snap["status"])
            try:
                w,m=self._clocks()
                if self._due(w,m):
                    self._clear("scan_stale")
                    return response(self._state)
                remaining=math.floor(1000*min(self._end_mono-m,
                    (self._end_wall-w).total_seconds()))
                if not 0<remaining<=90000:
                    self._clear("scan_stale")
                    return response(self._state)
                rows=[dict(symbol=x["symbol"],direction=x["direction"],
                           issuedAt=x["issuedAt"]) for x in snap["candidates"]]
                if not rows:
                    raise ValueError("empty qualified snapshot")
                return response("qualified_read_only",rows,remaining)
            except Exception:
                self._clear("clock_invalid")
                return response(self._state)

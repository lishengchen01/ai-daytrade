"""M1 cadence rehearsal. No production entry point, no push or order imports.
One instance owns rolling request accounting for all rounds, including failures.
All calls are injected by offline tests. No credentials are read or saved.
"""
from collections import deque
from datetime import datetime, time, timedelta
import math
from threading import Lock
from v1071.strategy import TW

LIMIT=45
WINDOW=60.0
SESSION_START=time(9,7)
SESSION_END=time(13,20)
ROUND_DEADLINE=50.0  # conservative research headroom, not a live setting

class BudgetBlocked(RuntimeError):
    pass

def _slot(now):
    if not isinstance(now,datetime) or now.tzinfo is None:
        raise ValueError("aware time required")
    return now.astimezone(TW).replace(second=0,microsecond=0)

class M1Rehearsal:
    def __init__(self, *, transport, monotonic, wall_clock, scan, sample):
        if sample is not True:
            raise ValueError("offline fixture only")
        self._transport=transport
        self._mono=monotonic
        self._wall=wall_clock
        self._scan=scan
        self._lock=Lock()
        self._times=deque()
        self._last=None
        self._last_mono=-math.inf
        # Conservative restart wait, including restart of another worker.
        self._not_before=self._clock()+WINDOW

    def _clock(self):
        t=self._mono()
        if not isinstance(t,(float,int)) or isinstance(t,bool) or not math.isfinite(t) or t<self._last_mono:
            raise BudgetBlocked("invalid monotonic clock")
        self._last_mono=t
        return t

    def _reserve(self):
        t=self._clock()
        while self._times and t-self._times[0]>=WINDOW:
            self._times.popleft()
        if t<self._not_before or len(self._times)>=LIMIT:
            raise BudgetBlocked("rolling request budget")
        self._times.append(t)

    def tick(self):
        def summary(status,requests=0,reused=0,qualified=0):
            return dict(status=status,requests=requests,group_reuses=reused,
                        fixture_qualified_count=qualified,sample=True,
                        direction="WAIT",push_allowed=False,place_order=False)
        if not self._lock.acquire(blocking=False):
            return summary("busy")
        try:
            now=self._wall()
            slot=_slot(now)
            local=now.astimezone(TW)
            if slot.weekday()>=5 or not SESSION_START<=local.time()<=SESSION_END:
                return summary("outside_session")
            if self._last is not None and slot<=self._last:
                return summary("already_evaluated_or_clock_rollback")
            began=self._clock()
            if began<self._not_before:
                return summary("warmup_or_cooldown")
            # Consume this minute before any request; never catch up or retry it.
            self._last=slot
            guard=_Round(self,slot,began)
            try:
                result=self._scan(guard,local)
            except Exception:
                guard.blocked=True
            if guard.blocked or not guard.within_window():
                return summary("blocked_or_overrun",guard.requests,guard.reused)
            # Retain only aggregate count; never return a real signal or payload.
            if not isinstance(result,(list,tuple)):
                return summary("bad_fixture_result",guard.requests,guard.reused)
            return summary("completed_fixture",guard.requests,guard.reused,len(result))
        finally:
            self._lock.release()

class _Round:
    def __init__(self,owner,slot,began):
        self.owner=owner;self.slot=slot;self.began=began
        self.requests=0;self.reused=0;self.blocked=False;self.groups={}

    def within_window(self):
        try:
            now=self.owner._wall()
            return (_slot(now)==self.slot and now.astimezone(TW).time()<=SESSION_END
                    and self.owner._clock()-self.began<ROUND_DEADLINE)
        except (ValueError,BudgetBlocked):
            return False

    def _call(self,name,*args,**kwargs):
        if self.blocked or not self.within_window():
            self.blocked=True
            raise BudgetBlocked("minute ended or round blocked")
        # Only successful industry membership queries within this round may
        # be reused. Never cache quote, candles or individual eligibility.
        key=(name,tuple(sorted(kwargs.items()))) if name=="tickers" else None
        if key is not None and key in self.groups:
            from copy import deepcopy
            self.reused+=1
            return deepcopy(self.groups[key])
        try:
            if self.requests>=LIMIT:
                raise BudgetBlocked("round request budget")
            self.owner._reserve()
            self.requests+=1
            r=getattr(self.owner._transport,name)(*args,**kwargs)
        except BudgetBlocked:
            self.blocked=True
            raise
        except Exception:
            # Including HTTP 429: no automatic retries, no later requests
            # during this round, and wait 60s from the failure.
            self.blocked=True
            self.owner._not_before=self.owner._clock()+WINDOW
            raise BudgetBlocked("transport failed") from None
        if not self.within_window():
            self.blocked=True
            raise BudgetBlocked("late response")
        if key is not None and isinstance(r,dict) and r.get("date")==self.slot.date().isoformat() and isinstance(r.get("data"),list):
            from copy import deepcopy
            self.groups[key]=deepcopy(r)
        return r

    def ticker(self,s):return self._call("ticker",s)
    def tickers(self,**kw):return self._call("tickers",**kw)
    def quote(self,s):return self._call("quote",s)
    def minute_candles(self,s):return self._call("minute_candles",s)

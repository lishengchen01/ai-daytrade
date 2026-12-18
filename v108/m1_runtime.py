"""Explicitly opt-in M1 candidate for the existing Windows singleton.
No independent process, no marker creation, no automatic orders.
Existing A/B gate definitions and private dispatch are reused unchanged.
"""
from collections import deque
from datetime import datetime, time, timedelta
from pathlib import Path
from copy import deepcopy
from threading import Lock
from time import sleep
import json
import math
from v1071.strategy import TW,candle_time,numeric

LIMIT=45
WINDOW=60
DEADLINE=50
MAX_BUDGET_WAIT=10.0  # total per round; not a retry
REQUEST_HEADROOM=12.0
ROOT=Path.home()/".ai-daytrade-private"
M1_OPT_IN=ROOT/"m1-v109-opt-in.json"
FIRST_POSSIBLE="2026-12-07"
EARLY_DAY="2026-12-04"
EARLY_CLEAN_REQUIRED=3

def approved_session(now,path=M1_OPT_IN):
    if not isinstance(now,datetime) or now.tzinfo is None:return None
    now=now.astimezone(TW)
    day=now.date().isoformat()
    if (day<FIRST_POSSIBLE and day!=EARLY_DAY) or now.weekday()>=5 or not time(9,7)<=now.time()<=time(13,20):return None
    from .standing_authorization import NAME,standing_session,planned_closed
    if planned_closed(now.date()):return None
    present,standing=standing_session(now,Path(path).with_name(NAME))
    if present:return standing
    try:
        with Path(path).open("rb") as f:raw=f.read(1025)
        if len(raw)>1024:return None
        c=json.loads(raw)
    except (OSError,ValueError,UnicodeError):return None
    if (not isinstance(c,dict) or set(c)!={"schema","enabled","trading_date","profile","mode","exchange_session_confirmed","owner_approved"}
        or c["schema"]!="m1-v109-one-session" or c["enabled"] is not True
        or c["trading_date"]!=day or c["profile"] not in ("A","B")
        or c["mode"] not in ("shadow","private-alerts")
        or c["exchange_session_confirmed"] is not True or c["owner_approved"] is not True):return None
    if day==EARLY_DAY and (c["profile"],c["mode"])!=("B","private-alerts"):return None
    return (day,c["profile"],c["mode"])

class Blocked(RuntimeError):pass

def minute(now):
    if not isinstance(now,datetime) or now.tzinfo is None:raise ValueError("aware time required")
    return now.astimezone(TW).replace(second=0,microsecond=0)

def closed_bars(payload,symbol,slot):
    """Never synthesize missing minute bars or treat current candle as closed.
    A discontinuous stream is blocked per symbol, not a valid zero signal.
    """
    if not isinstance(payload,dict):raise ValueError("bad candles")
    if (payload.get("symbol")!=symbol or payload.get("date")!=slot.date().isoformat()
        or payload.get("timeframe") not in (1,"1") or payload.get("sample")
        or not isinstance(payload.get("data"),list)):raise ValueError("bad candles")
    start=slot.replace(hour=9,minute=0)
    by={}
    for b in payload["data"]:
        t=candle_time(b["date"])
        if t.second or t.microsecond or t<start or t>slot:
            raise ValueError("unexpected candle timestamp")
        if t==slot:continue
        if t in by:raise ValueError("duplicate closed candle")
        o,h,l,c,v=(b[k] for k in ("open","high","low","close","volume"))
        if not all(numeric(x) for x in (o,h,l,c,v)) or not 0<l<=min(o,c)<=max(o,c)<=h or v<0:
            raise ValueError("bad candle")
        by[t]=b
    expected=[start+timedelta(minutes=i) for i in range(int((slot-start).total_seconds()//60))]
    if set(by)!=set(expected):raise ValueError("missing closed candles")
    return {**payload,"data":[by[t] for t in expected]}

class M1Runtime:
    def __init__(self,*,client,wall,monotonic,grant,settings,audit,dispatch,aggregate,sleeper=sleep):
        self.client=client;self.wall=wall;self.mono=monotonic;self.grant=grant
        self.settings=settings;self.audit=audit;self.dispatch=dispatch;self.aggregate=aggregate
        self.sleeper=sleeper
        self.times=deque();self.last=None;self.last_mono=-math.inf;self.lock=Lock()
        self.not_before=self.clock()+WINDOW
        self.early_clean=0;self.early_last=None;self.independent_cursor=0
    def clock(self):
        t=self.mono()
        if not numeric(t) or t<self.last_mono:raise Blocked("monotonic failure")
        self.last_mono=t
        return t
    def reserve(self):
        t=self.clock()
        while self.times and t-self.times[0]>=WINDOW:self.times.popleft()
        if t<self.not_before or len(self.times)>=LIMIT:raise Blocked("budget")
        self.times.append(t)
    def tick(self):
        now=self.wall().astimezone(TW)
        def state(status,r=None,q=0,diag=None,push=None):
            if r and r.slot.date().isoformat()==EARLY_DAY and status not in ("m1_early_observation","completed"):
                self.early_clean=0;self.early_last=None
            return {"version":"V1.09.1-shadow","checked_at":self.wall().astimezone(TW).isoformat(),
                    "status":status,"coverage_mode":"m1_trial",
                    "scan_slot":(r.slot if r else minute(now)).isoformat(),
                    "qualified_count":q,"requests":r.requests if r else 0,
                    "gate_counts":self.aggregate(diag or {}),
                    "m1_missing_or_invalid":r.invalid_bars if r else 0,
                    "m1_group_reuses":r.reused if r else 0,
                    **(r.bar_diagnostics if r else {}),
                    "m1_budget_wait_ms":int(r.waited*1000) if r else 0,
                    "m1_block_reason":r.block_reason if r else None,
                    **({"m1_native_peak":r.native_peak,"m1_elapsed_ms":r.elapsed_ms(),
                        "m1_complete_candle_sets":r.complete_bars} if r else {}),
                    **({"m1_early_clean":self.early_clean} if r and r.slot.date().isoformat()==EARLY_DAY else {}),
                    **(push or {"push_mode":"SHADOW_DISABLED","push_ready_count":0,
                                 "attempted_alerts":0,"notifications_sent":0})}
        if not self.lock.acquire(False):return state("busy")
        try:
            g=self.grant(now);slot=minute(now)
            if g is None:return state("outside_or_not_authorized")
            if self.last is not None and slot<=self.last:return state("already_evaluated")
            began=self.clock()
            if began<self.not_before:return state("warmup_or_cooldown")
            self.last=slot
            r=Round(self,slot,began)
            try:
                self.settings()
                # Keep original 5+2 rotation cadence and gates, only reevaluate
                # each closed minute. No broadened profile or grade mapping.
                index=(slot.hour*60+slot.minute-547)//5
                result=self.audit(r,now=now,coverage_slot=index,balanced=g[1]=="B",clock=self.wall,
                                  m1_research=g[2]=="shadow", owner_price_priority=g[2]=="private-alerts")
            except Exception:
                return state("blocked_or_error",r)
            if r.blocked or not r.within() or self.grant(self.wall())!=g:
                return state("blocked_or_overrun",r)
            if not isinstance(result,dict) or result.get("status")!="completed":
                return state("blocked_or_error",r)
            diag=result.get("diagnostics",{})
            verified=result.get("verified_signals",[])
            if not isinstance(verified,list):return state("blocked_or_error",r)
            # No new payload or signal ID. Existing durable day/side dedup
            # remains, even when an M1 re-evaluation rediscovers a signal.
            if g[2]=="shadow":
                return state("m1_shadow_completed",r,len(verified),diag)
            if g[0]==EARLY_DAY:
                if not r.native_clean():return state("m1_early_measurement_blocked",r,len(verified),diag)
                if self.early_last!=slot-timedelta(minutes=1):self.early_clean=0
                self.early_last=slot
                if self.early_clean<EARLY_CLEAN_REQUIRED:
                    self.early_clean+=1
                    return state("m1_early_observation",r,len(verified),diag)
            self.settings()
            if not r.within() or self.grant(self.wall())!=g:return state("blocked_or_overrun",r)
            def release_guard():
                try:
                    self.settings()
                    return r.within() and self.grant(self.wall())==g
                except Exception:
                    return False
            push=self.dispatch(result,now=self.wall(),allow_balanced=g[1]=="B",release_guard=release_guard)
            # Optional observations run only AFTER normal dispatch; a failed ETF
            # request cannot cancel an already completed primary scan.
            # Give the already-approved ETF observation its existing opportunity
            # before expanding optional stock research. Neither can block dispatch.
            from v109.etf_live_observation import observe_round
            try:
                etf=observe_round(r,g)
            except Exception:
                etf={"etf_observation_internal_error":1}
            from v109.independent_live_observation import observe
            try:
                # No expanded research after a paced or heavy round.
                cap=3 if r.requests<=29 and r.waited==0 and not r.blocked else 1
                independent=observe(r,g,max_observations=cap)
            except Exception:
                independent={"independent_internal_error":1}
            return state("completed",r,len(verified),diag,{**push,**independent,**etf})
        finally:
            self.lock.release()

class Round:
    def __init__(self,owner,slot,began):
        self.o=owner;self.slot=slot;self.began=began
        self.requests=0;self.reused=0;self.invalid_bars=0;self.groups={};self.blocked=False
        self.complete_bars=0;self.native_peak=0
        self.waited=0.0;self.block_reason=None
        self.independent_pool=()
        self.bar_diagnostics={k:0 for k in ("bars_missing_opening","bars_missing_internal","bars_missing_latest","bars_invalid_metadata_or_rows")}
        self.native_start=getattr(owner.client,"requests_made",None)
    def elapsed_ms(self):
        try:return int((self.o.clock()-self.began)*1000)
        except Exception:return None
    def native_clean(self):
        from v1071.fugle import FugleClient
        c=self.o.client
        return (type(c) is FugleClient and c.transport==c._http and type(self.native_start) is int
                and 0<self.requests==c.requests_made-self.native_start<=LIMIT
                and 0<self.native_peak<=LIMIT and self.complete_bars>0 and self.within())
    @property
    def requests_made(self):return self.requests
    def within(self):
        try:
            now=self.o.wall()
            return minute(now)==self.slot and now.astimezone(TW).time()<=time(13,20) and self.o.clock()-self.began<DEADLINE
        except (ValueError,Blocked):return False
    def _wait_capacity(self):
        # Reserve no request while waiting. Check both rolling windows; native
        # timestamps may be slightly later than the logical reservations.
        t=self.o.clock()
        windows=[self.o.times]
        from v1071.fugle import FugleClient
        c=self.o.client
        if type(c) is FugleClient and c.transport==c._http:
            windows.append(c._request_times)
        delay=0.0
        for times in windows:
            recent=[x for x in times if t-x<WINDOW]
            if len(recent)>=LIMIT:
                delay=max(delay,recent[-LIMIT]+WINDOW-t+0.025)
        if delay<=0:return
        remaining_minute=60-(self.o.wall()-self.slot).total_seconds()
        remaining_round=DEADLINE-(t-self.began)
        if (self.waited+delay>MAX_BUDGET_WAIT or
            delay+REQUEST_HEADROOM>=min(remaining_minute,remaining_round)):
            self.block_reason="rolling_budget_no_headroom"
            raise Blocked("rolling budget cannot wait safely")
        grant=self.o.grant(self.o.wall())
        if grant is None:raise Blocked("grant unavailable")
        self.o.sleeper(delay)
        after=self.o.clock()
        self.waited+=max(0.0,after-t)
        if (after<t+delay-0.001 or self.waited>MAX_BUDGET_WAIT or
            not self.within() or self.o.grant(self.o.wall())!=grant):
            self.block_reason="budget_wait_interrupted"
            raise Blocked("budget wait interrupted")
    def _call(self,name,*args,**kw):
        if self.blocked or not self.within():self.blocked=True;raise Blocked("late round")
        k=tuple(sorted(kw.items())) if name=="tickers" else None
        if k is not None and k in self.groups:
            self.reused+=1;return deepcopy(self.groups[k])
        try:
            if self.requests>=LIMIT:
                self.block_reason="round_budget";raise Blocked("round budget")
            self._wait_capacity()
            self.o.reserve();self.requests+=1
            data=getattr(self.o.client,name)(*args,**kw)
            times=getattr(self.o.client,"_request_times",None)
            if isinstance(times,deque):self.native_peak=max(self.native_peak,len(times))
        except Blocked:
            self.block_reason=self.block_reason or "rolling_or_clock_guard"
            self.blocked=True;raise
        except Exception:
            self.block_reason="transport_failure"
            self.blocked=True;self.o.not_before=self.o.clock()+WINDOW
            raise Blocked("transport failure") from None
        if not self.within():self.block_reason="late_response";self.blocked=True;raise Blocked("late response")
        if k is not None and isinstance(data,dict) and data.get("date")==self.slot.date().isoformat() and isinstance(data.get("data"),list):
            self.groups[k]=deepcopy(data)
        return data
    def ticker(self,s):return self._call("ticker",s)
    def tickers(self,**kw):return self._call("tickers",**kw)
    def quote(self,s):return self._call("quote",s)
    def capture_daily(self,daily,picks):
        from v109.independent_live_observation import pool
        try:self.independent_pool=pool(daily,self.slot,{p["symbol"] for p in picks})
        except Exception:self.independent_pool=()
    def minute_candles(self,s):
        p=self._call("minute_candles",s)
        from v109.live_local_patterns import inspect_bars
        try:
            _,_,_,flags=inspect_bars(p,s,self.slot)
            for k in ("missing_opening","missing_internal","missing_latest"):
                self.bar_diagnostics["bars_"+k]+=int(flags[k])
        except (ValueError,TypeError,KeyError,AttributeError,OverflowError):
            self.bar_diagnostics["bars_invalid_metadata_or_rows"]+=1
        try:
            out=closed_bars(p,s,self.slot);self.complete_bars+=1;return out
        except (ValueError,TypeError,KeyError,AttributeError):
            self.invalid_bars+=1
            return {"symbol":s,"date":self.slot.date().isoformat(),"timeframe":"1","data":[]}

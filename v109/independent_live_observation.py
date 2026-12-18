"""Independent public-volume pool and bounded read-only intraday observation."""
from datetime import date,timedelta
from pathlib import Path
import json
from v108.standing_authorization import START,END,planned_closed
from v1071.strategy import numeric,TW
from v109.live_local_patterns import research

MARKER=Path.home()/".ai-daytrade-private"/"independent-m1-observe.json"
def authorized(now,path=MARKER):
    try:
        with Path(path).open("rb") as f:raw=f.read(1025)
        if len(raw)>1024:return False
        c=json.loads(raw)
        if not isinstance(c,dict) or set(c)!={"schema","start_date","end_date","owner_approved"} or c["schema"]!="independent-m1-observe-v1" or c["owner_approved"] is not True:return False
        a,b=(date.fromisoformat(c[k]) for k in ("start_date","end_date"))
        today=now.astimezone(TW).date()
        return START<=a<=today<=b<=END and not planned_closed(today)
    except (OSError,ValueError,TypeError,AttributeError,OverflowError):return False

def previous_session(today):
    d=today-timedelta(days=1)
    while d.weekday()>=5 or planned_closed(d):d-=timedelta(days=1)
    return d

def pool(daily,slot,exclude=()):
    """Previous completed planned session, liquidity only, no change filter.
    Top 120 eligible public rows are a bounded initial research universe.
    Public volume is a ranking input, not verified broker eligibility.
    """
    if not isinstance(daily,dict) or not isinstance(daily.get("rows"),list):return ()
    expected=previous_session(slot.date()).isoformat()
    rows=[r for r in daily["rows"] if isinstance(r,dict) and r.get("date")==expected
          and isinstance(r.get("symbol"),str) and r["symbol"].isascii() and r["symbol"].isdigit() and len(r["symbol"])==4
          and numeric(r.get("volume")) and r["volume"]>0]
    if len({r["symbol"] for r in rows})!=len(rows):return ()
    return tuple(r["symbol"] for r in sorted(rows,key=lambda r:(-r["volume"],r["symbol"])) if r["symbol"] not in exclude)[:120]

LIVE_FAMILIES = {
    "opening_range_breakout": "breakout",
    "rolling_structure_breakout": "breakout",
    "relative_volume_breakout": "breakout",
    "bar_vwap_pullback": "pullback",
    "trend_pullback_resume": "pullback",
    "range_mean_reversion": "range_reversal",
}

def family_counts(hypotheses):
    """Count families and duplicate path evidence; not a trade-admission rule."""
    groups={}
    for side,names in hypotheses:
        if side not in ("LONG","SHORT") or any(n not in LIVE_FAMILIES for n in names):
            raise ValueError("unknown live observation path")
        if names:groups.setdefault(side,set()).update(names)
    paths=sum(len(names) for names in groups.values())
    families=sum(len({LIVE_FAMILIES[n] for n in names}) for names in groups.values())
    return paths, families, paths-families, int(len(groups)>1)

def observe(r,grant,authorize=authorized,*,max_observations=1):
    if type(max_observations) is not int or not 1<=max_observations<=3:
        raise ValueError('bounded observation cap')
    out={"independent_enabled":False,"independent_pool_size":len(r.independent_pool),
         "independent_calls":0,"independent_valid":0,"independent_invalid":0,
         "independent_skipped":0,"independent_path_evaluations":0,
         "independent_candidates":0,"independent_conflicts":0,"independent_unavailable":0,
         "independent_hit_paths":0,"independent_hit_families":0,"independent_overlap_paths":0}
    if not authorize(r.o.wall()) or r.o.grant(r.o.wall())!=grant:return out
    out["independent_enabled"]=True
    if not r.independent_pool:return out
    from v108.m1_runtime import LIMIT,WINDOW,DEADLINE,Blocked
    # Optional work never waits for capacity: recheck before each request,
    # retaining the existing eight-request reserve and deadline margin.
    for _ in range(min(max_observations,len(r.independent_pool))):
        t=r.o.clock();windows=[r.o.times]
        native=getattr(r.o.client,"_request_times",None)
        if native is not None:windows.append(native)
        if (r.blocked or not r.within() or r.requests>=LIMIT-8
            or any(sum(t-x<WINDOW for x in w)>=LIMIT-8 for w in windows)
            or min(DEADLINE-(t-r.began),60-(r.o.wall()-r.slot).total_seconds())<12):
            if not out["independent_calls"]:out["independent_skipped"]=1
            break
        try:r.o.settings()
        except Exception:
            if not out["independent_calls"]:out["independent_skipped"]=1
            break
        if not authorize(r.o.wall()) or r.o.grant(r.o.wall())!=grant:
            if not out["independent_calls"]:out["independent_skipped"]=1
            break
        i=r.o.independent_cursor % len(r.independent_pool)
        symbol=r.independent_pool[i];r.o.independent_cursor+=1
        before=r.requests
        try:
            p=r._call("minute_candles",symbol)
            result=research(p,symbol,r.slot)
            out["independent_valid"]+=int(bool(result["available"]))
            out["independent_unavailable"]+=int(not result["available"])
            out["independent_path_evaluations"]+=len(result["available"])
            for name in result["available"]:
                k="independent_evaluated_"+name;out[k]=out.get(k,0)+1
            for side,names in result["hypotheses"]:
                for name in names:
                    k="independent_hit_"+name;out[k]=out.get(k,0)+1
            hits,families,duplicates,conflict=family_counts(result["hypotheses"])
            out["independent_hit_paths"]+=hits
            out["independent_hit_families"]+=families
            out["independent_overlap_paths"]+=duplicates
            out["independent_candidates"]+=int(bool(result["hypotheses"]) and not conflict)
            out["independent_conflicts"]+=conflict
        except Blocked:
            out["independent_invalid"]+=1
            break
        except (ValueError,TypeError,KeyError,AttributeError,OverflowError):
            out["independent_invalid"]+=1
        finally:out["independent_calls"]+=r.requests-before
    return out

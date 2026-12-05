"""Fixed-signal cost sensitivity and chronological fixture replay.
No market downloads, parameter optimization, automatic weight changes or orders.
"""
from dataclasses import replace
from datetime import date,datetime
from v1071.strategy import numeric,TW
from v109.shared_replay import prepare_events,_simulate,validate

def cost_sensitivity(payload,daily,end,a,*,scenarios,**context):
    """Recompute one frozen event set under explicit added per-side bps.
    Extra bps are adverse execution-cost proxies, not simulated fill prices.
    """
    validate(a)
    if not isinstance(scenarios,(tuple,list)) or not 1<=len(scenarios)<=20:
        raise ValueError("explicit bounded cost scenarios required")
    seen=set();cases=[]
    for pair in scenarios:
        if not isinstance(pair,(tuple,list)) or len(pair)!=2:
            raise ValueError("entry and exit additional bps required")
        x,y=pair
        if not all(numeric(v) and v>=0 for v in (x,y)):
            raise ValueError("nonnegative finite bps required")
        if (x,y) in seen:raise ValueError("duplicate scenario")
        seen.add((x,y))
        case=replace(a,entry_bps=a.entry_bps+x,exit_bps=a.exit_bps+y)
        validate(case);cases.append((x,y,case))
    bars,events,paths=prepare_events(payload,daily,end,**context)
    return {"sample":True,"direction":"WAIT","place_order":False,"push_allowed":False,
            "signal_bars":len(events),"scenarios":[
            {"added_entry_bps":x,"added_exit_bps":y,
             "combined":_simulate(bars,events,case,"combined"),
             "per_path":{p:_simulate(bars,events,case,p) for p in paths}}
            for x,y,case in cases]}

def walk_forward_windows(dates,*,train_size,test_size):
    """Nonoverlapping forward test blocks with trailing train windows.
    No automatic tuning; final short block is explicitly excluded.
    """
    if (not isinstance(dates,(list,tuple)) or any(type(d) is not date for d in dates)
        or list(dates)!=sorted(set(dates)) or type(train_size) is not int
        or type(test_size) is not int or train_size<1 or test_size<1
        or len(dates)<train_size+test_size):
        raise ValueError("ordered unique session dates and positive sizes required")
    folds=[]
    for i in range(train_size,len(dates)-test_size+1,test_size):
        folds.append({"train":tuple(dates[i-train_size:i]),"test":tuple(dates[i:i+test_size])})
    used=train_size+len(folds)*test_size
    return {"folds":tuple(folds),"unused_tail":tuple(dates[used:]),"optimization_performed":False}

def frozen_forward_report(sessions,a,*,train_size,test_size):
    """Replay explicitly supplied synthetic sessions using fixed rules/costs.
    Training dates only define chronology; never fit a model. Report each
    held-out session separately, no false portfolio aggregation or annualization.
    """
    validate(a)
    if not isinstance(sessions,(list,tuple)) or len(sessions)>60:
        raise ValueError("bounded synthetic session sequence required")
    days=[];rule_contract=None
    for s in sessions:
        if not isinstance(s,dict) or not isinstance(s.get("end"),datetime) or s["end"].utcoffset() is None:
            raise ValueError("aware session end required")
        if s.get("payload",{}).get("sample") is not True or s.get("daily",{}).get("sample") is not True:
            raise ValueError("synthetic session only")
        context=s.get("context",{})
        if not isinstance(context,dict):raise ValueError("context mapping required")
        contract=(context.get("extra_rules"),context.get("final_rules"),
                  context.get("target_sector"),context.get("benchmark") is not None,
                  context.get("sector_payloads") is not None)
        if rule_contract is None:rule_contract=contract
        elif contract!=rule_contract:raise ValueError("rules must remain frozen across sessions")
        days.append(s["end"].astimezone(TW).date())
    plan=walk_forward_windows(days,train_size=train_size,test_size=test_size)
    byday=dict(zip(days,sessions));results=[]
    for f in plan["folds"]:
        reports=[]
        for d in f["test"]:
            s=byday[d]
            from v109.shared_replay import replay
            result=replay(s["payload"],s["daily"],s["end"],a,**s.get("context",{}))
            reports.append({"date":d.isoformat(),"report":result})
        results.append({"train_dates":tuple(d.isoformat() for d in f["train"]),"held_out":reports})
    return {"sample":True,"direction":"WAIT","place_order":False,"push_allowed":False,
            "optimization_performed":False,"folds":results,
            "unused_tail":tuple(d.isoformat() for d in plan["unused_tail"])}

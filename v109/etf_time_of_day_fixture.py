"""Synthetic-only separate ETF time-of-day momentum hypothesis.
Not an entry/exit rule, no live input, API, storage or dispatch.
Taiwan normal session 09:00-13:30; 30-minute blocks anchored at open.
Do not use a full session's outcome to form the morning hypothesis.
"""
from datetime import timedelta
from v109.independent_m1_research import build_snapshot

def morning_observations(payload, now):
    snap=build_snapshot(payload,now)
    start=snap.closed_at.replace(hour=9,minute=0,second=0,microsecond=0)
    m=snap.get(1)
    # Close-to-close returns for second and third 30-minute blocks.
    results={}
    for block in (2,3):
        edge=block*30
        results[str(block)]=None if len(m)<edge else m[edge-1].close/m[edge-31].close-1
    return {'returns':results,'sample':True,'push_allowed':False,'place_order':False,
            'available_at':{str(b):(start+timedelta(minutes=b*30)).isoformat() for b in (2,3)}}

def completed_session_comparison(payload, now):
    snap=build_snapshot(payload,now)
    morning=morning_observations(payload,now)
    m=snap.get(1)
    outcome=m[269].close/m[239].close-1 if len(m)==270 else None
    # Distinguish neutral from missing; sign agreement is descriptive only.
    def sign(x):return (x>0)-(x<0)
    compare={}
    for k,v in morning['returns'].items():
        compare[k]=None if v is None or outcome is None or v==0 or outcome==0 else sign(v)==sign(outcome)
    return {**morning,'last_half_hour_return':outcome,'sign_agreement':compare,
            'performance_measured':False,'deploy_allowed':False}

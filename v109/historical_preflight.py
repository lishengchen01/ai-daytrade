"""Local historical archive preflight, not a data downloader or a live adapter.
A manifest is an owner's assertion, not independent proof of rights or source.
No raw rows or identifiers returned. Does not relabel real data as synthetic.
"""
from datetime import date,datetime,timedelta,time
from hashlib import sha256
import json
from v1071.strategy import TW,numeric

def inspect_archive(raw,manifest):
    """Check exact bytes, explicit session dates and minute-open OHLCV schema.
    Missing minutes can mean no trades or absent data; never impute them.
    Contract expects one symbol and one market, standard 09:00–13:30 sessions.
    """
    if not isinstance(raw,bytes) or not 0<len(raw)<=64*1024*1024:
        raise ValueError("bounded local JSON bytes required")
    if not isinstance(manifest,dict) or manifest.get("private_research_authorized") is not True:
        raise ValueError("owner authorization declaration required")
    if (manifest.get("sha256")!=sha256(raw).hexdigest()
        or manifest.get("timestamp_semantics")!="minute_open"
        or manifest.get("price_basis") not in ("unadjusted","adjusted")
        or manifest.get("volume_unit") not in ("shares","lots","currency")
        or not isinstance(manifest.get("source"),str) or not manifest["source"].strip()
        or not isinstance(manifest.get("symbol"),str) or not manifest["symbol"].strip()):
        raise ValueError("missing or mismatched provenance contract")
    days=manifest.get("sessions")
    if not isinstance(days,list) or not days or len(days)>366:
        raise ValueError("explicit expected session dates required")
    parsed=[date.fromisoformat(d) for d in days]
    if parsed!=sorted(set(parsed)) or any(d.weekday()>=5 for d in parsed):
        raise ValueError("standard ordered session dates required")
    expected={datetime.combine(d,time(9),TW)+timedelta(minutes=i)
              for d in parsed for i in range(270)}
    payload=json.loads(raw)
    if (not isinstance(payload,dict) or payload.get("sample") is not False
        or payload.get("symbol")!=manifest["symbol"] or payload.get("timeframe") not in ("1",1)
        or not isinstance(payload.get("data"),list)):
        raise ValueError("real historical archive contract required")
    seen=set()
    for row in payload["data"]:
        t=datetime.fromisoformat(row["date"])
        if t.utcoffset() is None:raise ValueError("timezone missing")
        t=t.astimezone(TW)
        if t not in expected or t in seen:raise ValueError("out-of-session or duplicate timestamp")
        o,h,l,c,v=(row[k] for k in ("open","high","low","close","volume"))
        if not all(numeric(x) for x in (o,h,l,c,v)) or not 0<l<=min(o,c)<=max(o,c)<=h or v<0:
            raise ValueError("invalid OHLCV")
        seen.add(t)
    gaps=expected-seen
    return {"sessions":len(parsed),"expected_minutes":len(expected),"observed_minutes":len(seen),
            "missing_minutes_unresolved":len(gaps),
            "sessions_with_gaps":len({t.date() for t in gaps}),
            "sha256_matches":True,"strict_continuity":not gaps,
            "source_independently_verified":False,"license_independently_verified":False,
            "eligible_for_live":False,"real_replay_approved":False}

"""Local in-memory Fugle historical equity pilot. No trade or push path."""
from datetime import date,datetime,time,timedelta
from v1071.strategy import TW,numeric,candle_time

def _rows(payload,symbol,frame):
    if (not isinstance(payload,dict) or payload.get("sample") or payload.get("symbol")!=symbol
        or payload.get("exchange") not in ("TWSE","TPEx","TPEX")
        or payload.get("type") not in (None,"EQUITY")
        or str(payload.get("timeframe"))!=frame or payload.get("sort")!="asc"
        or not isinstance(payload.get("data"),list)):
        raise ValueError("unsupported historical response")
    return payload["data"]

def _ohlcv(row):
    o,h,l,c,v=(row[k] for k in ("open","high","low","close","volume"))
    if not all(numeric(x) for x in (o,h,l,c,v)) or not 0<l<=min(o,c)<=max(o,c)<=h or v<=0:
        raise ValueError("invalid historical OHLCV")
    return o,h,l,c,v

def inspect_equity_minutes(payload,symbol,day):
    """Regular listed/OTC board-lot equity only. Caller must independently
    verify instrument class and session. No trades vs lost data unresolved.
    Auction 13:25..13:29 is not expected; 13:30 is separate closing print.
    Average is provider cumulative, never substituted with future daily data.
    """
    if type(day) is not date or day.weekday()>=5 or day<date(2023,5,23):
        raise ValueError("unsupported historical day")
    start=datetime.combine(day,time(9),TW)
    continuous={start+timedelta(minutes=i) for i in range(265)}
    closing=start+timedelta(minutes=270)
    seen=set();previous=None;missing_average=0;opening_shares=0;opening_seen=0
    total_shares=0;closing_shares=0;max_average_deviation_bps=0.
    running_low=float("inf");running_high=0.
    avg_outside=0
    for row in _rows(payload,symbol,"1"):
        t=candle_time(row["date"])
        if t not in continuous and t!=closing:raise ValueError("unexpected minute/auction timestamp")
        if t in seen or previous is not None and t<=previous:raise ValueError("duplicate or unordered minute")
        previous=t;seen.add(t)
        o,h,l,c,v=_ohlcv(row)
        shares=v*1000
        if not numeric(shares) or shares!=int(shares):raise ValueError("invalid lot volume")
        total_shares+=int(shares)
        if t<start+timedelta(minutes=5):
            opening_seen+=1;opening_shares+=int(shares)
        if t==closing:closing_shares=int(shares)
        running_low=min(running_low,l);running_high=max(running_high,h)
        a=row.get("average")
        if a is None:
            missing_average+=1
        elif not numeric(a) or a<=0:
            raise ValueError("invalid cumulative average")
        elif not running_low<=a<=running_high:
            # Document rounding/provider discrepancy; don't invent a replacement.
            avg_outside+=1
            edge=running_low if a<running_low else running_high
            max_average_deviation_bps=max(max_average_deviation_bps,abs(a/edge-1)*10000)
    return {"expected_continuous_minutes":265,"observed_continuous_minutes":len(seen&continuous),
            "unresolved_continuous_gaps":len(continuous-seen),
            "scheduled_auction_minutes":5,"closing_print_present":closing in seen,
            "opening_minutes_observed":opening_seen,
            "average_missing_count":missing_average,"average_outside_observed_range_count":avg_outside,
            "average_max_range_deviation_bps":max_average_deviation_bps,
            "opening_board_lot_shares":opening_shares,"session_board_lot_shares":total_shares,
            "closing_board_lot_shares":closing_shares}

def inspect_previous_daily(payload,symbol,day):
    rows=_rows(payload,symbol,"D")
    if payload.get("adjusted") is True or len(rows)!=1 or rows[0].get("date")!=day.isoformat():
        raise ValueError("expected one unadjusted daily row")
    *_,v=_ohlcv(rows[0])
    if v!=int(v):raise ValueError("invalid daily shares")
    return int(v)

def pilot(client,symbol,day,previous_day,*,now,session_confirmed,ordinary_equity_confirmed):
    """Two bounded requests in same process. No archive, network retry,
    backtest, signal, account mutation, or order. Report quality counts only.
    Caller verifies previous session, normal equity and authorization.
    """
    if (session_confirmed is not True or ordinary_equity_confirmed is not True
        or type(day) is not date or type(previous_day) is not date
        or not date(2023,5,23)<=day or not previous_day<day
        or day.weekday()>=5 or previous_day.weekday()>=5
        or not isinstance(now,datetime) or now.utcoffset() is None
        or day>=now.astimezone(TW).date()):
        raise ValueError("confirmed past sessions and ordinary equity required")
    m=client.historical_candles(symbol,day,timeframe="1")
    q=inspect_equity_minutes(m,symbol,day)
    if not q["observed_continuous_minutes"]:raise ValueError("no continuous bars")
    d=client.historical_candles(symbol,previous_day,timeframe="D")
    previous=inspect_previous_daily(d,symbol,previous_day)
    if m["exchange"].upper()!=d["exchange"].upper():raise ValueError("exchange mismatch")
    # Cross-timeframe ratio is mixed trading populations, even after conversion.
    # Do not expose quantities or derived price/ratio; retention not settled.
    for k in ("opening_board_lot_shares","session_board_lot_shares","closing_board_lot_shares",
              "average_max_range_deviation_bps"):
        q.pop(k)
    return {**q,"previous_daily_volume_valid":previous>0,
            "volume_units_normalized":True,"volume_populations_identical":False,
            "mixed_volume_gate_approved":False,"official_average_field_checked":True,
            "real_replay_approved":False,"push_allowed":False,"place_order":False,
            "raw_saved":False}

"""R12: read-only diagnostics of the existing private aggregate scan history.
No network, scanner control, trading, push, credentials or market-price data.
"""
from collections import Counter, defaultdict
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
import argparse, json, sys

TW=timezone(timedelta(hours=8))
VERSION="V1.09.1-shadow"
START,END=time(9,7),time(13,20)
LIMIT=4*1024*1024
HISTORY=("shadow-v108-history.previous.jsonl","shadow-v108-history.jsonl")
STATUSES=frozenset(("completed","blocked_or_error","blocked_or_overrun",
    "busy","outside_session","outside_or_not_authorized","already_evaluated",
    "warmup_or_cooldown","m1_early_observation","m1_early_measurement_blocked",
    "m1_shadow_completed"))
METRICS=("qualified_count","requests","push_ready_count","attempted_alerts",
    "notifications_sent","push_provider_not_accepted","push_skip_expired",
    "push_skip_owner_price","push_skip_reserved_or_sent","push_stop_authorization",
    "push_stop_after_reservation","m1_missing_or_invalid","bars_missing_opening",
    "bars_missing_internal","bars_missing_latest","bars_invalid_metadata_or_rows",
    "m1_complete_candle_sets","independent_calls","independent_valid",
    "independent_invalid","independent_unavailable","independent_skipped",
    "independent_path_evaluations","independent_candidates","independent_conflicts",
    "independent_hit_paths","independent_hit_families","independent_overlap_paths")
PATHS=("bar_vwap_pullback","opening_range_breakout","range_mean_reversion",
    "relative_volume_breakout","rolling_structure_breakout","trend_pullback_resume")
GATES=frozenset((
    "盤後初篩候選數","預算內昨收候選數","盤後候選缺失或過期",
    "同業漲跌方向不一致或平盤","同業即時行情未通過驗證",
    "族群無有效產業別或交易所","族群方向未得到驗證",
    "大盤即時報價或方向未確認","覆蓋研究節省行情請求",
    "覆蓋研究大盤重新驗證","覆蓋研究大盤最終驗證失敗",
    "覆蓋研究同業最終驗證失敗","覆蓋研究優先保留已有訊號",
    "覆蓋研究額外掃描時間不足","覆蓋研究額外掃描額度不足",
    "覆蓋研究請求額度已用盡","覆蓋研究已離開掃描時段",
    "五分鐘策略或當沖資格條件未全數通過","完整多空條件通過",
    "個股狀態或交易資格元資料未通過","個股即時報價不完整或過期",
    "分鐘K資料格式不符合","資料欄位或行情 API 異常",
    *("策略未通過："+v for v in (
        "跳空幅度未達2至4%","B跳空幅度未達1至5%","B收盤端影線超過30%",
        "B首五分鐘量未達昨日5%","首根五分鐘K方向未符合",
        "首根五分鐘K影線超過20%","前五分鐘成交量未達昨日10%",
        "VWAP同方向條件未符合","大盤與族群同方向條件未符合",
        "突破後回踩條件未符合","個股現股當沖資格未完整核實","私人授權條件未確認")),
    *("策略前置："+v for v in (
        "行情格式錯誤","合成資料禁止觸發真實訊號","非台股正常進場時段",
        "交易日尚未由獨立來源確認","行情股票或日期不一致","試撮或暫停交易",
        "最後成交時間過期／未來","缺少有效最後成交時間",
        "缺少昨收、最新成交價或當日成交均價","前交易日成交量不足","缺少分鐘K線",
        "分鐘K線時間重複","分鐘K線時間或欄位錯誤","首根五分鐘K尚未完整",
        "首根五分K振幅／成交量無效","策略前置驗證未通過（未分類）"))
))
SAFE={"policy":"R12/local-aggregate-diagnostics-v1","network_requests":0,
      "scanner_modified":False,"push_sent_by_diagnostic":False,"order_placed":False,
      "raw_saved":False,"strategy_evaluated":False,"deploy_allowed":False,
      "iphone_delivery_verified":False,"unique_stock_coverage_verified":False}
def _stamp(s):
    if not isinstance(s,str):raise ValueError()
    t=datetime.fromisoformat(s)
    if t.utcoffset() is None:raise ValueError()
    return t.astimezone(TW)

def _num(x):
    return type(x) is int and 0<=x<=1000000

def _signature(path):
    try:
        s=path.stat()
        return (s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns)
    except OSError:return None

def load(root):
    """Read only the two fixed files. A racing append/rotation is flagged."""
    paths=[root/n for n in HISTORY];before=[_signature(p) for p in paths]
    rows=[];info=Counter()
    for p in paths:
        try:
            if p.is_symlink():info["unreadable_files"]+=1;continue
            with p.open("rb") as f:raw=f.read(LIMIT+1)
            if len(raw)>LIMIT:info["oversized_files"]+=1;continue
            info["files_read"]+=1
            if p.name==HISTORY[1]:info["current_file_read"]=1
        except FileNotFoundError:info["missing_files"]+=1;continue
        except OSError:info["unreadable_files"]+=1;continue
        for line in raw.splitlines():
            if not line.strip():continue
            try:
                row=json.loads(line.decode("utf-8-sig"))
                if not isinstance(row,dict):raise ValueError()
                rows.append(row)
            except (ValueError,UnicodeError):info["invalid_lines"]+=1
    info["files_changed_during_read"]=sum(a!=_signature(p) for a,p in zip(before,paths))
    return rows,dict(info)

def expected_slots(day,as_of):
    a=datetime.combine(day,START,TW);b=datetime.combine(day,END,TW)
    # Current minute may still be running. The theoretical time-window is not
    # independent verified TWSE calendar evidence.
    end=min(b,as_of.astimezone(TW).replace(second=0,microsecond=0)-timedelta(minutes=1))
    return set(a+timedelta(minutes=i) for i in range(max(0,int((end-a).total_seconds()//60)+1))) if day.weekday()<5 else set()

def summarize(rows, day, as_of, file_info=None):
    if type(day) is not date or as_of.utcoffset() is None or day>as_of.astimezone(TW).date():
        raise ValueError("invalid session/as_of")
    expected=expected_slots(day,as_of)
    grouped=defaultdict(list);status=Counter();quality=Counter();seen=set()
    # Exact repeats across rotation are ignored. Distinct completed rows in
    # the same slot are conflicting, never silently double-counted.
    for row in rows:
        if not isinstance(row,dict):quality["invalid_records"]+=1;continue
        try:at=_stamp(row.get("checked_at"))
        except (ValueError,TypeError,OverflowError):
            quality["invalid_timestamp_records"]+=1;continue
        if at.date()!=day or at>as_of.astimezone(TW):continue
        if row.get("version")!=VERSION:
            quality["other_version_records"]+=1;continue
        if "scan_slot" not in row:
            if START<=at.time()<=END:quality["in_session_missing_slot"]+=1
            continue
        try:
            slot=_stamp(row["scan_slot"])
            if slot.second or slot.microsecond or slot>at:raise ValueError()
        except (ValueError,TypeError,OverflowError):
            quality["invalid_slot_records"]+=1;continue
        if slot not in expected:continue
        fingerprint=json.dumps(row,sort_keys=True,ensure_ascii=True,separators=(",",":"))
        if fingerprint in seen:quality["identical_duplicates"]+=1;continue
        seen.add(fingerprint)
        state=row.get("status")
        state=state if isinstance(state,str) and state in STATUSES else "other"
        status[state]+=1
        grouped[slot].append((state,row))
    completed=[];conflicts=0;noncompleted=0
    for slot,records in sorted(grouped.items()):
        matches=[r for state,r in records if state=="completed"]
        if len(matches)==1:completed.append(matches[0])
        elif len(matches)>1:conflicts+=1
        else:noncompleted+=1
    sums=Counter();known=Counter();gates=Counter();unknown_count=0
    gate_rounds=0;pool=[];path_evals=Counter();path_known=Counter();modes=Counter()
    for r in completed:
        for k in METRICS:
            if _num(r.get(k)):sums[k]+=r[k];known[k]+=1
        if _num(r.get("independent_pool_size")):pool.append(r["independent_pool_size"])
        for p in PATHS:
            key="independent_evaluated_"+p
            if _num(r.get(key)):path_evals[p]+=r[key];path_known[p]+=1
        g=r.get("gate_counts")
        if isinstance(g,dict):
            gate_rounds+=1
            for k,v in g.items():
                if not _num(v):quality["invalid_gate_counts"]+=1;continue
                if k in GATES:gates[k]+=v
                else:unknown_count+=v
        mode=r.get("push_mode")
        modes[mode if mode in ("LOCAL_PRIVATE_ENABLED","SHADOW_DISABLED") else "other_or_unknown"]+=1
    qualified_rounds=sum(_num(r.get("qualified_count")) and r["qualified_count"]>0 for r in completed)
    file_info=file_info or {}
    issue=(bool(file_info) and not file_info.get("current_file_read")) or any(file_info.get(k,0) for k in ("unreadable_files","oversized_files","invalid_lines","files_changed_during_read"))
    return {**SAFE,"date":day.isoformat(),"as_of":as_of.astimezone(TW).isoformat(),
        "status":"NO_USABLE_COMPLETED_SLOTS" if not completed else "AGGREGATE_DIAGNOSTIC_READY",
        "history_integrity_review_required":bool(issue or conflicts or quality.get("invalid_records") or
            quality.get("invalid_timestamp_records") or quality.get("invalid_slot_records") or
            quality.get("in_session_missing_slot")),
        "schedule_is_reference_not_verified_calendar":True,
        "scheduled_elapsed_slots":len(expected),"observed_slots":len(grouped),
        "first_observed_slot":min(grouped).isoformat() if grouped else None,
        "last_observed_slot":max(grouped).isoformat() if grouped else None,
        "completed_slots":len(completed),"noncompleted_slots":noncompleted,
        "conflicting_completed_slots":conflicts,"unobserved_slots":len(expected)-len(grouped),
        "file_integrity":file_info,"record_quality":dict(quality),"status_record_counts":dict(status),
        "qualified_positive_slots":qualified_rounds,"metrics":dict(sums),
        "metrics_known_completed_slots":dict(known),"push_modes":dict(modes),
        "gate_counts":dict(gates),"gate_count_rounds":gate_rounds,
        "other_gate_count":unknown_count,"independent_pool_size_max":max(pool,default=None),
        "independent_path_evaluation_counts":dict(path_evals),
        "independent_path_known_slots":dict(path_known),
        "interpretation":"Counts are candidate/round occurrences, not unique stocks or trades. Marginal gate counts do not identify single-gate counterfactuals. Provider acceptance is not device delivery."}

def display(r):
    m=r["metrics"];k=r["metrics_known_completed_slots"];n=r["completed_slots"]
    def show(key):return str(m.get(key,"N/A"))+(" (partial)" if k.get(key,0)!=n else "")
    print("R12 READ-ONLY |",r["date"],"|",r["as_of"][11:19])
    print("elapsed / observed / completed / noncompleted / conflict / missing:",
        *(r[k] for k in ("scheduled_elapsed_slots","observed_slots","completed_slots",
                        "noncompleted_slots","conflicting_completed_slots","unobserved_slots")))
    print("qualified / ready / attempted / sent / provider reject:",
        *(show(k) for k in ("qualified_count","push_ready_count","attempted_alerts",
                            "notifications_sent","push_provider_not_accepted")))
    print("requests / independent pool max / calls / valid / paths / candidates:",
        show("requests"),r["independent_pool_size_max"],*(show(k) for k in
        ("independent_calls","independent_valid","independent_path_evaluations","independent_candidates")))
    print("push modes:",r["push_modes"])
    print("quality review:",r["history_integrity_review_required"],"files:",r["file_integrity"])
    print("Gate counts (may overlap; counts are occurrences, not stocks):")
    g=r["gate_counts"]
    for name in ("盤後初篩候選數","預算內昨收候選數","族群方向未得到驗證",
                 "五分鐘策略或當沖資格條件未全數通過","完整多空條件通過"):
        print(" ",name,":",g.get(name,"N/A"))
    top=[(name,v) for name,v in g.items() if name.startswith(("策略未通過：","策略前置："))]
    for name,v in sorted(top,key=lambda x:(-x[1],x[0]))[:8]:print(" ",name,":",v)
    print("Unknown gate count:",r["other_gate_count"],"| performance NOT evaluated | NO changes")

def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--date",type=date.fromisoformat,help="Taiwan date (default today)")
    parser.add_argument("--save",action="store_true",help="save separate aggregate JSON in current directory")
    args=parser.parse_args(argv);now=datetime.now(TW);day=args.date or now.date()
    if day>now.date():parser.error("future date not supported")
    rows,info=load(Path.home()/".ai-daytrade-private")
    report=summarize(rows,day,now,info)
    display(report)
    if args.save:
        dst=Path.cwd()/("Daytrade_R12_Diagnostic_"+now.strftime("%Y%m%d_%H%M%S_%f")+".json")
        try:
            with dst.open("x",encoding="utf-8") as f:json.dump(report,f,ensure_ascii=False,allow_nan=False,indent=2)
            print("Aggregate report:",dst.name)
        except OSError:print("Aggregate report not saved; console remains available.")
    return 0 if report["completed_slots"] else 2

if __name__=="__main__":raise SystemExit(main())

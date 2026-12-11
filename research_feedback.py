"""Operational review only. No trading recommendations, model weights or network."""
from collections import Counter, defaultdict

def operational_review(rows):
    groups=defaultdict(list)
    for r in rows:
        if r.get('coverage_mode')=='m1_trial':
            groups[r.get('version','unknown')].append(r)
    versions={}
    for version, items in sorted(groups.items()):
        states=Counter(r['status'] for r in items)
        completed=states['completed']
        blocked=sum(states[k] for k in ('blocked_or_overrun','blocked_or_error','m1_early_measurement_blocked'))
        eligible=completed+blocked
        counts={}
        for k in ('qualified_count','push_ready_count','attempted_alerts','notifications_sent'):
            values=[r.get(k) for r in items]
            counts[k]={'known_rows':sum(v is not None for v in values),'total':sum(v for v in values if v is not None)}
        reasons=Counter(r.get('block_reason','unknown') for r in items if r['status'] in ('blocked_or_overrun','blocked_or_error','m1_early_measurement_blocked'))
        diagnostic_counts=defaultdict(list)
        for r in items:
            for k,v in r.get('diagnostics',{}).items():diagnostic_counts[k].append(v)
        diagnostics={k:{'known_rows':len(v),'value':max(v) if k in ('m1_native_peak','independent_pool_size') else sum(v)}
                     for k,v in sorted(diagnostic_counts.items())}
        versions[version]={'recorded_rounds':len(items),'status_counts':dict(states),
            'eligible_rounds':eligible,'completed_rounds':completed,
            'completion_rate':completed/eligible if eligible else None,
            'block_reasons':dict(reasons),'event_counts':counts,'diagnostics':diagnostics}
    return {'by_scanner_version':versions,'target':0.90,'scope':'recorded eligible M1 rounds only',
            'market_coverage_measured':False,'trading_performance_measured':False,
            'note':'Excludes warmup and observation-only statuses from denominator; missing rounds unknown. Event counts may repeat signals. No causal or profit inference.'}

def adoption_review(category,evidence):
    """Conservative evidence checklist, never a deployment permission."""
    required={
        'A':('reproduced','regression_passed','privacy_review','rollback_plan'),
        'B':('hypothesis_registered','independent_control','out_of_sample','prospective','independent_replication'),
        'C':('hypothesis_registered','independent_control','out_of_sample','prospective','independent_replication','costs','stress','simulation','risk_review','owner_approval')
    }
    if category not in required or not isinstance(evidence,dict):
        raise ValueError('unknown review')
    missing=[key for key in required[category] if evidence.get(key) is not True]
    return {'category':category,'missing':missing,'status':'research_only' if category=='B' else 'blocked' if missing else 'eligible_for_manual_review',
            'deploy_allowed':False}


def daily_review(rows, day):
    """One day of observed operations; no inference of trading outcomes."""
    rows=[r for r in rows if r.get('checked_at','').startswith(day+'T')]
    op=operational_review(rows)
    current=op['by_scanner_version'].get('V1.09.0-shadow')
    selected=[r for r in rows if r.get('version')=='V1.09.0-shadow' and r.get('coverage_mode')=='m1_trial']
    completed=[r for r in selected if r['status']=='completed']
    gates=Counter()
    for r in completed:
        gates.update(r.get('gates',{}))
    enabled=[r.get('observation_enabled') for r in completed]
    findings=[]
    if not selected:
        findings.append('no_current_m1_records')
    elif not completed:
        findings.append('no_completed_rounds')
    else:
        rate=current['completion_rate']
        if rate is not None and rate<0.90:
            findings.append('recorded_completion_below_target')
        events=current['event_counts']
        q=events['qualified_count']
        a=events['attempted_alerts']
        sent=events['notifications_sent']
        if q['known_rows']<len(selected) or a['known_rows']<len(selected) or sent['known_rows']<len(selected):
            findings.append('incomplete_event_counters')
        elif q['total']==0:
            findings.append('no_qualified_signal_observed')
        elif a['total']==0:
            findings.append('qualified_without_dispatch_attempt_check_guards')
        elif sent['total']==0:
            findings.append('dispatch_attempt_without_acceptance')
        elif sent['total']>0:
            findings.append('provider_acceptance_not_device_receipt')
        if enabled and all(v is False for v in enabled):
            findings.append('independent_observation_disabled')
        elif not any(v is True for v in enabled):
            findings.append('independent_observation_unknown')
        else:
            findings.append('independent_observation_enabled_in_some_rounds')
    return {'day':day,'operational_review':op,'findings':findings,
            'etf_observation':etf_review(completed),
            'gate_counts_completed_only':dict(gates.most_common()),
            'independent_enabled_rounds':sum(v is True for v in enabled),
            'independent_enabled_known_rounds':sum(v is not None for v in enabled),
            'gate_counts_may_overlap':True,
            'device_receipt_verified':False,'profitability_measured':False}


def etf_review(rows):
    """Technical acceptance only; missing counters never mean zero calls."""
    flags=[r.get('etf_observation_enabled') for r in rows]
    keys=('calls','valid','invalid','skipped','transport_stop','internal_error')
    counts={}
    for k in keys:
        values=[r.get('diagnostics',{}).get('etf_observation_'+k) for r in rows]
        values=[v for v in values if type(v) is int and v>=0]
        counts[k]={'known_rounds':len(values),'total':sum(values) if values else None}
    active=[r for r in rows if r.get('etf_observation_enabled') is True]
    state='no_observed_rounds' if not rows else 'unknown'
    if active:
        state='enabled_no_valid_observation_confirmed'
        if any(r.get('diagnostics',{}).get('etf_observation_valid',0)>0 for r in active):
            state='valid_observation_confirmed'
    elif rows and all(v is False for v in flags):
        state='disabled'
    return {'state':state,'completed_rounds':len(rows),
            'enabled_rounds':len(active),'known_authorization_rounds':sum(type(v) is bool for v in flags),
            'counts':counts,'both_products_verified':False,'phone_transport_verified':False,
            'trading_performance_measured':False,
            'scope':'aggregate counters only; cannot identify which ETF was valid'}

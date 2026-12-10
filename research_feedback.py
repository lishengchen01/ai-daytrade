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
        diagnostics={k:{'known_rows':len(v),'value':max(v) if k=='m1_native_peak' else sum(v)}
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

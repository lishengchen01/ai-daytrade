"""Private aggregate-only measurement for a later M1 release candidate.
Counts local logical reservations and native urllib invocations, not provider
billing, redirects, network packets or other processes. No raw request times,
stock identifiers, headers, URLs, exceptions, prices or account data exported.
"""
KEYS=frozenset(("reservations","rolling_peak","budget_denials","urlopen_calls","http_failures","max_call_ms"))
DELTAS=("reservations","budget_denials","urlopen_calls","http_failures")
def valid_counters(m):
    return (isinstance(m,dict) and set(m)==KEYS
            and all(type(v) is int and 0<=v<=10**12 for v in m.values())
            and m["rolling_peak"]<=m["reservations"]
            and m["http_failures"]<=m["urlopen_calls"]<=m["reservations"])
def round_metrics(before,after,elapsed,logical_requests,logical_peak):
    out={"schema":"m1-local-measurement-v1",
         "round_elapsed_ms":elapsed if type(elapsed) is int and 0<=elapsed<=10**12 else None,
         "logical_requests":logical_requests,
         "logical_peak_60s_session":logical_peak,
         "native_metrics_available":False,
         "native_counts_consistent":False}
    if not valid_counters(before) or not valid_counters(after) or any(after[k]<before[k] for k in KEYS):
        return out
    d={k:after[k]-before[k] for k in DELTAS}
    out.update(native_metrics_available=True,
               native_counts_consistent=(0<=d["http_failures"]<=d["urlopen_calls"]<=d["reservations"]<=logical_requests),
               native_reservations=d["reservations"],native_urlopen_calls=d["urlopen_calls"],
               native_failures=d["http_failures"],native_budget_denials=d["budget_denials"],
               native_peak_60s_session=after["rolling_peak"],
               native_max_call_ms_session=after["max_call_ms"])
    return out

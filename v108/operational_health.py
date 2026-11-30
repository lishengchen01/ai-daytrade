"""Owner-only operational metadata, no quotes, identifiers or trading actions."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import json
import re
import hmac

TW = timezone(timedelta(hours=8))
ROOT = Path.home() / ".ai-daytrade-private"
SCANNER_STATES = {"completed", "outside_session", "outside_market",
                  "blocked_or_error", "data_blocked", "no_candidates",
                  "api_error", "push_blocked"}
MAX_AGE = 660

def read_small(path):
    try:
        with Path(path).open("rb") as f:
            raw = f.read(65537)
        if len(raw) > 65536:
            return {}
        result = json.loads(raw)
        return result if isinstance(result, dict) else {}
    except (OSError, ValueError, UnicodeError):
        return {}

def timestamp(value, now):
    try:
        dt = datetime.fromisoformat(value)
        if dt.tzinfo is None or dt > now:
            return None, None
        return dt.astimezone(TW).isoformat(), (now-dt).total_seconds()
    except (ValueError, TypeError, OverflowError):
        return None, None

def count(v):
    return v if type(v) is int and 0 <= v <= 100000 else None

def snapshot(root=ROOT, now=None):
    now = now or datetime.now(TW)
    root = Path(root)
    scan = read_small(root / "shadow-v108-status.json")
    collector = read_small(root / "v109-research" / "collector_status.json")
    checked, age = timestamp(scan.get("checked_at"), now)
    ct, ca = timestamp(collector.get("checked_at"), now)
    state = scan.get("status")
    valid = scan.get("version") == "V1.08.2-shadow" and isinstance(state, str) and state in SCANNER_STATES
    recent = valid and age is not None and age <= MAX_AGE
    cvalid = collector.get("collector_version") == "1.09.1"
    ok, errors, limited, requests = (count(scan.get(k)) for k in
        ("fugle_http_success", "fugle_http_error", "fugle_rate_limited", "requests"))
    api = "unverified"
    # A successful HTTP response is not proof of valid live market data.
    if recent and state in ("outside_session", "outside_market"):
        api = "not_checked_outside_session"
    elif recent and state == "api_error":
        api = "error"
    elif recent and state == "completed" and None not in (ok, errors, limited, requests):
        if limited > errors or ok > requests or requests > ok + errors:
            api = "unverified"
        elif limited:
            api = "rate_limited"
        elif errors:
            api = "partial_error" if ok else "error"
        elif ok and requests == ok:
            api = "http_success_only"
        elif requests == 0 and ok == 0:
            api = "not_attempted"
    return {
        "schema": "daytrade-operational-health-v1",
        "checked_at": now.astimezone(TW).isoformat(),
        "scanner": {"state": state if recent else ("stale" if valid and checked else "unknown"),
                    "last_reported_state": state if valid else "unknown",
                    "checked_at": checked if valid else None,
                    "fresh": bool(recent)},
        "collector": {"state": ("recent" if ca is not None and ca <= MAX_AGE else "stale") if cvalid and ct else "unknown",
                      "checked_at": ct if cvalid else None},
        "fugle": {"state": api, "http_success": ok if recent and state == "completed" else None,
                  "http_error": errors if recent and state == "completed" else None,
                  "rate_limited": limited if recent and state == "completed" else None}
    }

def authorized(root, supplied, fingerprint, owner_matches):
    # Separate local opt-in and credential; never reuse the push pairing token.
    cfg = read_small(Path(root) / "operational-health-opt-in.json")
    token = cfg.get("token")
    expected = cfg.get("device_sha256")
    if (cfg.get("enabled") is not True or not isinstance(token, str)
            or not re.fullmatch(r"[0-9a-f]{64}", token)
            or not isinstance(expected, str) or not re.fullmatch(r"[0-9a-f]{64}", expected)
            or not isinstance(supplied, str) or not isinstance(fingerprint, str)
            or not re.fullmatch(r"[0-9a-f]{64}", supplied)
            or not re.fullmatch(r"[0-9a-f]{64}", fingerprint)):
        return False
    return (hmac.compare_digest(token, supplied)
            and hmac.compare_digest(expected, fingerprint)
            and owner_matches(root, expected))

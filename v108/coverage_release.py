"""Local, single-session candidate opt-in. No writes, network or credential reads.

Missing, malformed, expired or off-session configuration means original five.
Installation and operator authorization are separate from this module.
"""
from datetime import datetime, timedelta, time
from pathlib import Path
import json

ROOT = Path.home() / ".ai-daytrade-private"
OPT_IN = ROOT / "coverage-v109-opt-in.json"


def selected_slot(now, path=OPT_IN):
    if not isinstance(now, datetime) or now.tzinfo is None:
        return None
    if now.utcoffset() != timedelta(hours=8) or now.weekday() >= 5:
        return None
    if not time(9, 7) <= now.time() <= time(13, 20):
        return None
    try:
        with Path(path).open("rb") as f:
            raw = f.read(1025)
        if len(raw) > 1024:
            return None
        cfg = json.loads(raw)
    except (OSError, ValueError, UnicodeError):
        return None
    if (not isinstance(cfg, dict)
            or set(cfg) != {"schema", "enabled", "trading_date"}
            or cfg.get("schema") != "coverage-v109-one-session"
            or cfg.get("enabled") is not True
            or cfg.get("trading_date") != now.date().isoformat()):
        return None
    return (now.hour * 60 + now.minute - (9 * 60 + 7)) // 5

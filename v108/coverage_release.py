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


BALANCED_OPT_IN = ROOT / "balanced-v109-opt-in.json"
BALANCED_TRIAL_DATE = "2026-12-04"

def selected_balanced_slot(now, path=BALANCED_OPT_IN):
    """Separate, explicitly activated single-day B trial; absent means A."""
    if not isinstance(now, datetime) or now.tzinfo is None:
        return None
    if (now.utcoffset() != timedelta(hours=8) or now.weekday() >= 5
            or now.date().isoformat() != BALANCED_TRIAL_DATE
            or not time(9,7) <= now.time() <= time(13,20)):
        return None
    try:
        with Path(path).open("rb") as f:
            raw = f.read(1025)
        if len(raw)>1024:
            return None
        cfg=json.loads(raw)
    except (OSError,ValueError,UnicodeError):
        return None
    if (not isinstance(cfg,dict) or set(cfg)!={"schema","enabled","trading_date"}
            or cfg.get("schema")!="balanced-v109-one-session"
            or cfg.get("enabled") is not True
            or cfg.get("trading_date")!=BALANCED_TRIAL_DATE):
        return None
    return (now.hour*60+now.minute-(9*60+7))//5


OBSERVATION_OPT_IN = ROOT / "observation-v109-opt-in.json"

def observation_allowed(now, path=OBSERVATION_OPT_IN, balanced_path=BALANCED_OPT_IN):
    """No C marker is created by this program. Separate written scope and
    explicit local date-bound owner opt-in required; default never sends C.
    """
    if selected_balanced_slot(now, balanced_path) is None:
        return False
    try:
        with Path(path).open("rb") as f:
            raw=f.read(1025)
        if len(raw)>1024:return False
        cfg=json.loads(raw)
    except (OSError,ValueError,UnicodeError):
        return False
    return (isinstance(cfg,dict) and set(cfg)=={"schema","enabled","trading_date","observation_scope_confirmed","phone_label_verified"}
            and cfg["schema"]=="observation-v109-one-session"
            and cfg["enabled"] is True and cfg["observation_scope_confirmed"] is True
            and cfg["phone_label_verified"] is True and cfg["trading_date"]==now.date().isoformat())

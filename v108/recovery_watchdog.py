"""Candidate watchdog for the EXISTING Windows shadow task. Default read-only.

Never starts Python scanner directly, stops a task, changes a schedule, requests
market data, sends push, reads credentials, or operates a broker. The optional
--recover-once mode starts only the existing verified task if stopped and stale.
Installation/scheduling and remote alert delivery require separate acceptance.
"""
import argparse
import ctypes
from ctypes import wintypes
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import tempfile

TASK = "AI-Daytrade-V108-Shadow"
VERSION = "V1.08.2-shadow"
STALE = 660
COOLDOWN = 900
MAX_ATTEMPTS = 2
WINDOW = 3600
ROOT = Path.home() / ".ai-daytrade-private"
STATUS = ROOT / "shadow-v108-status.json"
STATE = ROOT / "scanner-recovery-state.json"


def read_json(path):
    try:
        with Path(path).open("rb") as f:
            raw = f.read(65537)
        if len(raw) > 65536:
            return None
        value = json.loads(raw)
        return value if isinstance(value, dict) else None
    except (OSError, ValueError, UnicodeError):
        return None


def age_of(status, now):
    try:
        if not isinstance(status, dict) or status.get("version") != VERSION:
            return None
        stamp = datetime.fromisoformat(status["checked_at"])
        if stamp.tzinfo is None:
            return None
        return (now - stamp).total_seconds()
    except (TypeError, ValueError, KeyError, OverflowError):
        return None


def decide(task, age):
    if not isinstance(task, dict) or task.get("verified") is not True:
        return "task_unverified"
    if task.get("enabled") is not True:
        return "task_disabled"
    if age is not None and age < 0:
        return "clock_invalid"
    state = task.get("state")
    if state == "Running":
        return "heartbeat_recent" if age is not None and age <= STALE else "running_heartbeat_unverified"
    if state != "Ready":
        return "task_state_unverified"
    if age is None:
        return "heartbeat_missing_or_invalid"
    if age <= STALE:
        return "ready_grace_period"
    return "recoverable_stopped"


def attempts_from(saved, now):
    if not isinstance(saved, dict) or saved.get("schema") != 1:
        raise ValueError("invalid recovery state")
    values = saved.get("attempts")
    if not isinstance(values, list) or len(values) > 10:
        raise ValueError("invalid attempts")
    times = []
    for value in values:
        stamp = datetime.fromisoformat(value)
        if stamp.tzinfo is None or stamp > now:
            raise ValueError("invalid recovery clock")
        if (now - stamp).total_seconds() < WINDOW:
            times.append(stamp)
    if times != sorted(times):
        raise ValueError("invalid attempt order")
    return times


def may_attempt(times, now):
    return len(times) < MAX_ATTEMPTS and (
        not times or (now - times[-1]).total_seconds() >= COOLDOWN)


def write_state(path, value):
    path = Path(path)
    tmp = None
    try:
        fd, tmp = tempfile.mkstemp(prefix=".scanner-recovery-", dir=path.parent)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(value, f, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        if tmp and os.path.exists(tmp):
            os.unlink(tmp)


def transition(previous, current):
    # Local event only. Do not treat task start request as recovered.
    if previous == current:
        return None
    if current == "heartbeat_recent":
        return "scanner_heartbeat_recovered" if previous not in (None, "heartbeat_recent") else None
    return "scanner_health_state_changed"


# Verify the original task action and principal, never output task command lines.
# The same PowerShell invocation rechecks identity/state immediately before Run.
PS = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$task = Get-ScheduledTask -TaskName 'AI-Daytrade-V108-Shadow' -TaskPath '\'
$identity = [System.Security.Principal.WindowsIdentity]::GetCurrent()
$sid = $task.Principal.UserId
if ($sid -notmatch '^S-\d-') {
  $sid = ([System.Security.Principal.NTAccount]::new($sid)).Translate([System.Security.Principal.SecurityIdentifier]).Value
}
$actions = @($task.Actions)
$expected = [IO.Path]::GetFullPath((Join-Path $env:DAYTRADE_RECOVERY_ROOT 'v108\start_hidden.py'))
$verified = $false
if ($actions.Count -eq 1) {
  $a = $actions[0]
  $exe = [string]$a.Execute
  $arg = ([string]$a.Arguments).Trim()
  $exe = $exe.Trim('"')
  $argMatches = ($arg -ieq ('"' + $expected + '"')) -or ($arg -ieq $expected -and $expected -notmatch '\s')
  $verified = ($sid -eq $identity.User.Value) -and
      ([string]$task.Principal.LogonType -eq 'Interactive') -and
      ([string]$task.Principal.RunLevel -eq 'Limited') -and
      ([string]$task.Settings.MultipleInstances -eq 'IgnoreNew') -and
      ([IO.Path]::IsPathRooted($exe)) -and
      ([IO.Path]::GetFileName($exe) -ieq 'pythonw.exe') -and
      (Test-Path -LiteralPath $exe -PathType Leaf) -and
      (Test-Path -LiteralPath $expected -PathType Leaf) -and $argMatches
}
$state = [string]$task.State
$enabled = [bool]$task.Settings.Enabled
$requested = $false
if ($env:DAYTRADE_RECOVERY_RUN -eq 'YES' -and $verified -and $enabled -and $state -eq 'Ready') {
  Start-ScheduledTask -InputObject $task
  $requested = $true
}
[pscustomobject]@{
  verified = [bool]$verified
  enabled = $enabled
  state = $state
  execution_limit = [string]$task.Settings.ExecutionTimeLimit
  restart_count = [int]$task.Settings.RestartCount
  ignore_new = ([string]$task.Settings.MultipleInstances -eq 'IgnoreNew')
  requested = $requested
} | ConvertTo-Json -Compress
"""


def task_query(project, run=False):
    if os.name != "nt":
        return {}
    env = os.environ.copy()
    env["DAYTRADE_RECOVERY_ROOT"] = str(Path(project).resolve())
    env["DAYTRADE_RECOVERY_RUN"] = "YES" if run else "NO"
    exe = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    try:
        p = subprocess.run([str(exe), "-NoProfile", "-NonInteractive", "-Command", PS],
                           env=env, capture_output=True, timeout=30, check=False)
        if p.returncode:
            return {}
        value = json.loads(p.stdout.decode("utf-8-sig"))
        if not isinstance(value, dict):
            return {}
        return {k: value.get(k) for k in
                ("verified", "enabled", "state", "execution_limit",
                 "restart_count", "ignore_new", "requested")}
    except (OSError, ValueError, UnicodeError, subprocess.TimeoutExpired):
        return {}


class WindowsGuard:
    def __enter__(self):
        if os.name != "nt":
            raise RuntimeError("Windows required")
        self.win = ctypes.WinDLL("kernel32", use_last_error=True)
        self.win.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
        self.win.CreateMutexW.restype = wintypes.HANDLE
        self.win.CloseHandle.argtypes = [wintypes.HANDLE]
        self.handle = self.win.CreateMutexW(None, False, "Local\\AI_Daytrade_Recovery_Watchdog")
        error = ctypes.get_last_error()
        if not self.handle or error == 183:
            if self.handle:
                self.win.CloseHandle(self.handle)
            raise RuntimeError("another watchdog or mutex failure")
        return self

    def __exit__(self, *unused):
        self.win.CloseHandle(self.handle)


def check(project, *, recover=False, query=task_query, status_path=STATUS,
          state_path=STATE, now=None):
    now = now or datetime.now(timezone.utc)
    task = query(project)
    age = age_of(read_json(status_path), now)
    health = decide(task, age)
    result = {"health": health, "age_seconds": int(age) if age is not None else None,
              "task": task, "action": "read_only"}
    if not recover:
        return result
    # Only explicit recover mode persists local event/attempt metadata.
    state_path = Path(state_path)
    saved = read_json(state_path) if state_path.exists() else {"schema": 1, "attempts": []}
    try:
        times = attempts_from(saved, now)
    except (ValueError, TypeError, OverflowError):
        result["action"] = "recovery_state_invalid"
        return result
    event = transition(saved.get("health"), health)
    state = {"schema": 1, "health": health,
             "checked_at": now.isoformat(), "attempts": [x.isoformat() for x in times],
             "event": event}
    result["event"] = event
    eligible = health == "recoverable_stopped" and may_attempt(times, now)
    if eligible:
        # Persist the attempt BEFORE requesting Run. Failure or crash consumes a slot.
        state["attempts"].append(now.isoformat())
    write_state(state_path, state)
    if eligible:
        second = query(project, run=True)
        result["action"] = "start_requested" if second.get("requested") is True else "start_not_confirmed"
    else:
        result["action"] = "cooldown" if health == "recoverable_stopped" else "no_start"
    return result


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--recover-once", action="store_true")
    a = p.parse_args()
    if os.name != "nt":
        print("Windows only")
        return 1
    project = Path(__file__).resolve().parents[1]
    try:
        with WindowsGuard():
            print(json.dumps(check(project, recover=a.recover_once), ensure_ascii=False, indent=2))
    except (OSError, RuntimeError, ValueError):
        print("Recovery check failed safely; no additional start request.")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

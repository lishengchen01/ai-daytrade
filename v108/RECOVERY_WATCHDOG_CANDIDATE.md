# P0 Windows scanner recovery candidate — not installed

## Existing behavior and suspected failure
The original installer creates an ONLOGON task. Windows Task Scheduler has a default 72-hour execution limit, but the actual installed settings must be read before attributing the interruption to that limit. The scanner already has a same-session mutex. Preserve all original tasks, owner grants and private files.

## Candidate
- Read-only by default: python -B -m v108.recovery_watchdog.
- Explicit --recover-once is a separate local opt-in. It requests Start-ScheduledTask only for the existing root task, same Windows user SID, expected absolute pythonw/start_hidden action, interactive limited principal, enabled, IgnoreNew and Ready, with a valid heartbeat older than 660 seconds.
- Running-but-stale, unknown, disabled, missing/invalid heartbeat or future clock never start or stop anything. A missing status is a manual repair case.
- Persist attempt reservation before Run; at most 2 attempts in a rolling hour and at least 15 minutes apart. A separate Windows mutex prevents concurrent watchdog invocations.
- Local state transitions only; a start request is not recovery. Fresh heartbeat plus Running confirms liveness, not market or push health.
- No market requests, credentials, broker operations, private push changes or remote notification delivery. No automatically installed watchdog yet.

## Next acceptance gate
After trading: verify actual task owner/action/settings, task time limit, logon trigger, restart conditions, battery behavior and duplicate policy; export original task XML into a private local backup, never upload it. Assess native scheduler restart settings and bounded watchdog installation only after Windows integration tests. Use same interactive account, not SYSTEM or password storage; no unattended login claims. Check underlying process/scheduler state, sleep, reboot, missing heartbeat, cooldown and restoration. Local health event delivery to iPhone needs a distinct authorized message type, independent deduplication and a separate end-to-end test; never reuse signal/test-push messages. No change to existing push pairing. For rollback disable/remove only a separately installed watchdog (if any) and restore backed-up scheduler settings, leaving original scanner and push intact.

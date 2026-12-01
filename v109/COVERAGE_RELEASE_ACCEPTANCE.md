# Coverage candidate — Windows release acceptance (not deployed)

## Scope
Only v1071/scanner.py, v1071/audit_live.py, v108/shadow_loop.py and new v108/coverage_release.py are required runtime files. Do not replace the entire local repository or change status.py, local_dispatch, strategy, signal_bridge, Fugle transport, push_service, existing key/opt-in/database, browser, other scheduled tasks or live risk limits. The candidate defaults to original five. Only an explicit local one-session marker can select the candidate; no installer creates the marker.

## Acceptance before installation
1. After TW trading, check latest status and verify existing task owner, action, and IgnoreNew. Export task XML locally. Separately repair PT72H/RestartCount=0 using the previously reviewed scheduler repair; verify the new settings. Never stop the push server. No service/account change.
2. Confirm the actual installed runtime versions and local file permissions, using Git blob IDs below (normalized UTF-8 text with LF). Unknown or locally modified files block wholesale replacement; review diff first. Do not auto-repair ACL or overwrite modified files.
3. Stage the four candidate runtime files and tests in a separate directory. Verify trusted commit and exact file versions. Backup original three files and original ACLs locally, keep backups outside the public repository; do not copy private credentials or market history. Run compile/import/offline tests under ordinary owner account. Never run a second live scan.
4. Require explicit owner acceptance for a one-session rollout. Stop only original scanner after hours, ensure stopped, replace only reviewed files while preserving ACLs, verify installed bytes, import and restart only existing task. Check fresh outside_session heartbeat and original mode. If any step fails, restore original files and task, verify fresh heartbeat. No production deployment has been performed here.

## Runtime version comparison (Git blob IDs)
| File | Original | Candidate |
|---|---|---|
| v1071/scanner.py | 8340c579ef8446575537a6cc7d7b0a3e2f5f99a0b | e04f8bc2fe2e363e0332cbd6c5fde188e71c56b4 |
| v1071/audit_live.py | 88e7f802437631dbcf4d00bd2babebaa9c459b49 | f203ebca8deb122d3f8d007ece6347b06db9e3da |
| v108/shadow_loop.py | 0f6a78729e6a99fc6f5a66f5f7a62157e66c76fc | 737ed97bab3beb2c53abfa165a2aa83dead162a4 |
| v108/coverage_release.py | absent | 3e60fdd66bbfb8332356e008062f751de2e8244c |
| v1071/strategy.py | 0e4a5740b96af960527f7b61cf26eb8c7ad21ce9 | unchanged |
| v108/local_dispatch.py | 4f61c6f64629c8674651872bae42447625dee982 | unchanged |
| v108/signal_bridge.py | 37a397b399e9262a99cc914abf0e72fa5defafa8 | unchanged |
| v1071/fugle.py | de1004f2b596aab5b4032475d7b0a3e2f5f99a0b | unchanged |
| v1071/push_service.py | 02a0f6d592a86de07798b1128bd8c5c08f23662c | unchanged |
| v108/start_hidden.py | 4d7454d50be1806e50e24968fcf577969e264775 | unchanged |

## One-session trial and rollback
Do not create the marker until deployment and source/authorization review succeed. Marker path: user's private directory, coverage-v109-opt-in.json. Schema exact keys schema="coverage-v109-one-session", enabled=true, trading_date=explicit approved exchange trading date. No automatic daily renewal. Missing, invalid, removed, wrong-date, outside-session marker selects original five. Removal affects next round, not current round; full rollback restores previous files after stopping only scanner. No duplicate processes; no automatic new scheduler or new market-data endpoints.

Candidate checks original five first; at most two rotating extras only if no qualified signal yet, at most 60s elapsed before starting extras, and room for 7 calls under 45-call round cap. Stop adding candidates as soon as an extra qualifies. This guard is not a guarantee of total network latency. Revalidate final original quote timestamps; 90s unchanged, no re-stamping at dispatch. All original nine conditions unchanged, same owner-only dispatch/SQLite dedup and original permissions. The candidate cannot guarantee higher frequency or performance. Monitor original-vs-trial aggregate requests, completed rounds, qualified/push-ready/attempt/provider accepted counts, elapsed delays and actual iPhone receipt (if a legitimate signal occurs); if failures or regressions, remove marker, then restore files if needed. No fake push, no broker order, no new storage or cross-device quote payloads.

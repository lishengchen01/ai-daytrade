# Notification history — candidate only, not authorized or deployed
2026-12-15. Current production V1.08.8 keeps original 90-second volatile signal lifetime, seven-day aggregate operational counts. Do not change production retention based on this document.
The owner's 2026-12-04 provider reply approved the proposed transient private iPhone use and referred historical storage scope/duration to exchange rules. Explicit approval of additional iPhone history is not established. No private email text, address, identifiers or signals in this repository.

Proposed scope (pending written clarification):
- Only the owner's own accepted private notifications; stock code, locally looked-up public name, long/short candidate, original signal time, strategy profile, local notification display-request outcome. Not a receipt/read/execution proof.
- Proposed retention at most rolling 168 hours from original signal issuance, subject to any shorter permitted term; no renewal upon read. Manual clear, no cloud sync, public export or sharing, no prices, OHLCV, orders, account data, keys or raw payload.
- Current signals remain in memory for 90 seconds; expired cards are historical only, not actionable. Never replay an expired push or reconstruct old details from OS notifications, dedup keys or logs. Do not backfill.
- This candidate is a pure in-memory synthetic preview. No production integration, no persistence, no API calls, no feature flag that enables actual storage. Production release requires a separate review and implementation after scope, device and retention permission are verified.
- Future implementation needs owner authorization, device pairing, strict allowlist, bounded storage, expiry and purge on access/startup/revocation, clear UI, clock rollback safeguards, no-sync storage verification, and iOS lifecycle acceptance. Browser timers alone cannot guarantee deletion while the app is suspended; if a permitted hard deletion deadline cannot be guaranteed, do not release that storage architecture.
- CI checks only synthetic data and boundary rules. Real iPhone read/write/purge, private delivery and performance not established.
- Research feedback: distinguish display request accepted, notification click, actual read and order; no inferences from aggregate counters. No changes to scan or trading rules.

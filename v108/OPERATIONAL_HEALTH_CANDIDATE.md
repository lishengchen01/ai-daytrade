# Private operational health candidate (not deployed)

This is an isolated candidate for the existing Windows scanner and private HTTPS service. It does not enable intraday selection or order actions.

## Data and security
- Read only the existing local scanner/collector aggregate JSON, never Drive or GitHub-hosted private files.
- Publish only allowlisted timestamps, state enums and integer REST diagnostics through the authenticated private route. No market values, individual securities, credentials, endpoints, account data or error messages.
- The scanner records successful parsed HTTP responses, request errors and rate-limit blocks without additional Fugle requests. HTTP success is not proof of complete or timely market data. Legacy scan files have no counters; the correct result is unverified.
- The 660-second freshness limit matches the existing collector; it is not proof the process is still running. Non-session is not API success. Official holiday calendar is still pending.
- Default disabled. The local owner must explicitly enable operational-health-opt-in.json under .ai-daytrade-private with a new independent randomly generated 64-character lowercase hexadecimal token and the existing approved single-device SHA-256 fingerprint. Never reuse the push pairing token. Keep this file local with restricted permissions. No secrets in GitHub, Drive, logs, URLs, chat or shell history.
- The browser submits the independent credential only on a manual check and clears the input. The subscription endpoint hash is a binding to the approved registered subscription, not cryptographic proof of device possession. Before real deployment, verify private network access, TLS, reverse-proxy no-log/no-cache policy, rate limits and device authorization; otherwise do not enable the route.

## QA and rollback
Before installation, obtain complete candidate revision, review CI and diff, back up the current local code, identify actual Windows task/service commands and confirm the private server runs on the same Windows account/root. Do not replace the private settings, DB, VAPID keys or existing pairing. A new route requires deliberate Windows service update and restart outside trading hours. Do not run a second scanner.
Test unknown/stale state, no-requests state, HTTP success/error/429, rejected credentials and changed subscriptions. Verify existing private push and scanner after restart, and only then enable front-end health access. Real Fugle checks occur on the existing scanner's next authorized market scan; do not make additional requests solely for this panel. If regression occurs, disable local health opt-in and restore prior code/services; preserve the original tasks and subscription. No production deployment is performed by this PR.

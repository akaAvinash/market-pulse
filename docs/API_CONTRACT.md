# API v1 — frozen for parallel implementation
Base `http://127.0.0.1:8765/api/v1`. All timestamps ISO 8601 with offset (UTC or IST), display IST. Prices INR, OI/volume raw units, percent numeric percent (0.45 = 0.45%), nullable unknowns. `NIFTY` and `BANKNIFTY` enum. Dates ISO YYYY-MM-DD. Fixture is normative shape; JSON schema is normative for snapshots. All mock values synthetic. Keep API shape stable; change via reviewed contract PR only.

| Method/path | Response |
|---|---|
| GET /health | `{status: "ok", version: "1.0", mode: "MOCK"}`; service liveness, not feed readiness |
| GET /expiries?underlying=NIFTY | `{underlying, expiries: ["2030-01-08"], as_of, source, mode}`; sorted, available unexpired dates |
| GET /snapshot?underlying=NIFTY&expiry=2030-01-08 | `snapshot.schema.json`; if omitted expiry selects nearest available; explicit unsupported date returns 404; valid empty data returns 200 with mode UNAVAILABLE and empty chain |
| WS /stream (optional M2) | client subscribes `{underlying, expiry}`; server sends `{type:"snapshot_available", session_id, sequence}` only; REST fallback polling; no raw tick stream exposed |

HTTP 400 invalid query, 404 unknown expiry, 503 provider unavailable with no usable cache, 422 malformed FastAPI input if standardized to documented error shape. Errors `{error:{code,message,retryable}}`; sanitize upstream messages. Cache headers no-store. Health independent of market state. Unknown underlying 400/422. Snapshot sequence monotonic per session_id, not across restarts; frontend uses request generation and session ID to reject outdated responses. Quote age calculated from exchange as-of; no heartbeat promotion. Snapshot includes both indices, selected underlying regime, all known strike rows for selected expiry, candidate references, and coverage. Missing side null. Candidate must refer to matching row/side/expiry and pass gates; mock candidates explicitly simulated. Candidate labels: `DIRECTIONAL`, `WATCH_ONLY`. `no_trade` true if no directional candidate. `mode` is MOCK/LIVE/STALE/CLOSED/UNAVAILABLE; mock never reported LIVE. Session OPEN/CLOSED/UNKNOWN separately; do not infer exchange status from machine local time.

Calculator is a frontend pure function, no API endpoint required. UI-selected lot size comes from contract side; no universal fixed lot. `contracts/fixtures/calculator_cases.json` supplies expected values. API version changes require cross-thread coordination.

For the demo fixture, 2030 dates and lot sizes are synthetic; use a fixed replay clock (or regenerate timestamps on each mock snapshot) and never compare replay timestamps to real wall time for LIVE status. Coverage represents quotes available among the provider-listed strikes in the selected scope, not coverage of the entire exchange. `strength` is a nullable 0–100 heuristic score. `as_of` is the snapshot data watermark, not a heartbeat; individual quote timestamps govern candidate freshness.

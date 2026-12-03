# Backend milestone memory

- Branch: feat/backend-m1, based on merged main 73a1ff4.
- Implemented: loopback FastAPI v1, fixed synthetic replay for two indices and two expiries each, immutable cached generation, completed-candle regime and per-side ranking.
- Verification: 47 backend tests passed. The Uvicorn loopback smoke test returned health, both expiry lists and all four snapshots. Shared contract validation passed.
- Limitations: M1 uses a fixed replay clock and one immutable generation per process. The live provider, changing feed state and owner-operated entitlement check remain M2 work.
- Next: Codex review and owner approval for M1, then sync main for M2.

## M2 Kite integration

- Branch: feat/backend-m2, based on merged main 0e1f22e.
- Implemented: read-only Kite market-data transport, background quote and candle refresh, dated instrument metadata, paced batching, stale-cache retention, safe failure states, explicit session input and loopback API integration.
- Tests: synthetic Kite HTTP transport, loopback API contract, stale/recovery, closed/unknown sessions, authorization rejection, and worker shutdown.
- Pending: owner-operated live entitlement and quote verification. The desktop client still needs live REST integration.

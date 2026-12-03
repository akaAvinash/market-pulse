# Backend milestone memory

- Branch: feat/backend-m1, based on merged main 73a1ff4.
- Implemented: loopback FastAPI v1, fixed synthetic replay for two indices and two expiries each, immutable cached generation, completed-candle regime and per-side ranking.
- Verification: 47 backend tests passed. The Uvicorn loopback smoke test returned health, both expiry lists and all four snapshots. Shared contract validation passed.
- Limitations: M1 uses a fixed replay clock and one immutable generation per process. The live provider, changing feed state and owner-operated entitlement check remain M2 work.
- Next: Codex review and owner approval for M1, then sync main for M2.

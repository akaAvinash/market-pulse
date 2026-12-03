# Market Pulse — Arctic Blue
A read-only, Windows-first floating market intelligence widget. NIFTY 50 and BANK NIFTY spot quotes, selectable option expiries, scrollable option chain, ranked CE/PE candidates, market regime, and hypothetical premium-move P&L. No order placement or auto-trading.

![Approved Arctic Blue design](design/arctic-blue-reference.png)

## Start here
1. Extract the ZIP into a fresh local folder on your Windows PC. Open that folder in Codex, not the ZIP itself. Read `AGENTS.md` and `docs/PROJECT_SPEC.md`.
2. Run `prompts/00_BOOTSTRAP.md` in thread A (frontend). This is the only thread allowed to bootstrap GitHub. Review the public-file manifest and authenticate GitHub CLI if prompted. The intended repo is `akaAvinash/market-pulse` (verify the authenticated owner and name availability).
3. Enable automatic Codex GitHub code review using `docs/REVIEW_WORKFLOW.md`. Protect main and verify the initial setup PR is reviewed before implementation. Only the initial empty anchor commit is exempt from PR review.
4. Start thread A with `prompts/01_FRONTEND.md` and thread B with `prompts/02_BACKEND.md` from the same reviewed main commit in separate Git worktrees. Attach the PNG to A if Codex cannot read it directly. Never share a writable checkout.
5. Merge each reviewed milestone with owner approval. Use `prompts/03_INTEGRATION_RELEASE.md` in thread A after the two initial PRs merge; B continues backend fixes only. `prompts/04_REVIEW_FIX.md` is reusable in either thread.

## Architecture
PySide6 Windows desktop frontend -> local FastAPI service at 127.0.0.1:8765 -> provider adapter (mock by default; Kite or optional existing Finshot bridge when authorized). REST snapshots and optional WebSocket invalidations. No cloud backend is required. SQLite is optional for cached instrument metadata only, not secrets. Provider tokens remain local. See contract and fixture under `contracts/`.

## Status
This is a specification and implementation starter, not a working application. Repository creation, live feed, PR reviews and Windows package have not been executed. Sample data and UI mockup are illustrative, not live or valid trading recommendations. Image expiry and lot size are not authoritative. No license is assigned by this bundle; the owner can choose one before public reuse.

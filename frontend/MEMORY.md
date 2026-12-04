# Frontend thread memory

- Branch: feat/frontend-m1, based on merged main 5a969ae.
- Fixture demo: floating PySide6 window, quote cards, sparkline and regime, expiry selector, option chain with spot and ATM markers, candidates, and local Decimal P&L.
- Verification: 11 frontend tests passed with the offscreen Qt platform on Windows and Python 3.13.12.
- Fixture limitations: ten reference strikes on one NIFTY expiry and no BANK NIFTY option chain. Native DPI and multi-monitor behavior still need manual verification.
- Next: review frontend changes, then wire loopback snapshots in M2 after M1 approval.

## Integrated desktop and opening quotes

The desktop integration branch builds on backend revision `bd8041a`. It packages the authenticated local API with the widget. A saved Kite session enables full-mode streaming for both indices and all listed contracts in each selected expiry. The UI reads the memory cache every 250 ms, labels exchange times and marks old prices. Historical candle and previous-session OI requests run outside the UI thread. The calculator retains its selected entry as the market moves.

Revision `a72ef63` passed 90 Windows tests, contract validation, both packaged mock checks and a live desktop check of both indices and their ATM calls and puts. Its Codex review reported no findings. The next revision supplies the dated December 4–31 session calendar and a regression test for market open, holidays, expiry-day close and user overrides. An opening replay exercises 09:15 prices during trend warmup. Individual instruments can remain unchanged and OI change needs the prior trading session's contract data. The remaining gate is current-HEAD Codex review and owner-controlled merge.
## Watch candidates

The `feat/always-show-watch-options` branch displays the highest-scoring eligible call and put during a fresh open session. Sideways trends, limited quote coverage and low scores permit watch labels only. The no-trade tooltip explains quote coverage. Verify the reviewed release on Windows before promotion.

The fix/kite-quote-batches branch caps REST quote batches at 200 after live diagnostics found HTTP 400 on a larger batch with a valid session. Live REST refresh returned both chains. All 91 tests and contract validation passed. Next is Codex review and owner merge approval.

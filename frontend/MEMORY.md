# Frontend thread memory

- Branch: feat/frontend-m1, based on merged main 5a969ae.
- Fixture demo: floating PySide6 window, quote cards, sparkline and regime, expiry selector, option chain with spot and ATM markers, candidates, and local Decimal P&L.
- Verification: 11 frontend tests passed with the offscreen Qt platform on Windows and Python 3.13.12.
- Fixture limitations: ten reference strikes on one NIFTY expiry and no BANK NIFTY option chain. Native DPI and multi-monitor behavior still need manual verification.
- Next: review frontend changes, then wire loopback snapshots in M2 after M1 approval.

## Integrated desktop and opening quotes

The desktop integration branch builds on backend revision `bd8041a`. It packages the authenticated local API with the widget. A saved Kite session enables full-mode streaming for both indices and all listed contracts in each selected expiry. The UI reads the memory cache every 250 ms, labels exchange times and marks old prices. Historical candle and previous-session OI requests run outside the UI thread. The calculator retains its selected entry as the market moves.

On Windows, `python -m pytest -q frontend/tests backend/tests` passed 90 synthetic tests and `python scripts/validate_contract.py` passed. The opening replay exercises 09:15 prices during trend warmup. The read-only live check observed both index streams. Individual instruments can remain unchanged and OI change needs the prior trading session's contract data. The next gate is Codex review of the stacked integration PR and owner-controlled merge. The supplied calendar covers December 4, 2026.

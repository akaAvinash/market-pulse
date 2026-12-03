# Frontend thread memory

- Branch: feat/frontend-m1, based on merged main 5a969ae.
- Fixture demo: floating PySide6 window, quote cards, sparkline and regime, expiry selector, option chain with spot and ATM markers, candidates, and local Decimal P&L.
- Verification: 11 frontend tests passed with the offscreen Qt platform on Windows and Python 3.13.12.
- Fixture limitations: ten reference strikes on one NIFTY expiry and no BANK NIFTY option chain. Native DPI and multi-monitor behavior still need manual verification.
- Next: review frontend changes, then wire loopback snapshots in M2 after M1 approval.

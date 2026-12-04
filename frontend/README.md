# Market Pulse desktop frontend

For the integrated app and Kite Session workflow, see [Windows desktop release](../release/README.md). The standalone fixture widget below remains available for UI development.

The fixture-powered Windows demo runs locally with Python and PySide6. It needs no backend, broker connection or credentials.

From the repository root in PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r frontend/requirements.txt
Push-Location frontend
..\.venv\Scripts\python.exe -m market_pulse
Pop-Location
```

Select an index and expiry to browse the ten-strike synthetic reference fixture. Click a call or put cell to load that contract into the hypothetical premium P&L calculator. The opposite-side PE card is watch-only. The BANK NIFTY spot card is available, while option chain and expiry data are supplied for NIFTY alone. **MOCK** identifies the synthetic replay. Prices, timestamps, expiry and lot sizes are illustrative.

Run the calculator and widget tests from the repository root:

```powershell
$env:PYTHONPATH = (Resolve-Path frontend).Path
$env:QT_QPA_PLATFORM = "offscreen"
.\.venv\Scripts\python.exe -m pytest -q frontend/tests
```

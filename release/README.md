# Windows desktop release

## Integrated development run

From the repository root using PowerShell 7 and Python 3.12 x64:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r release/requirements.txt
$env:PYTHONPATH = "frontend;backend"
.\.venv\Scripts\python.exe -m market_pulse.desktop --mock
```

The desktop owns its loopback backend and shuts it down on exit. It starts in mock mode when no session has been saved. Import the local credential file or enter the API key and secret once. After setup, **Kite Session** immediately opens Zerodha login. Sign in, paste the request token or entire callback URL into the single field, then click **Connect**. The credentials are saved in Windows Credential Manager for the current user.

Kite access tokens ordinarily expire at 06:00 IST the next day. Renew from the same dialog before the next trading session. The dialog also accepts an exchange-calendar JSON file. Unknown dates stay unverified and suppress rankings. The dated calendar in this directory is for the December 4, 2026 check. It is based on the NSE F&O holiday circular and the session hours in effect before the December 7 timing changes.

- [Kite token lifecycle](https://kite.trade/docs/connect/v3/user/#response-attributes)
- [NSE 2026 F&O holidays](https://nsearchives.nseindia.com/content/circulars/FAOP71777.pdf)
- [NSE market hours](https://betanseapi.nseindia.com/static/market-data/market-timings)
- [NSE December 7 changes](https://betanseapi.nseindia.com/static/trade/continuous-markets-FAQs)

## Build and verify the installer

Install or locate Inno Setup 6 on the build machine. With a reviewed integration revision and owner approval, build the per-user installer:

```powershell
.\release\build-windows.ps1 -Version 0.1.0 -Python .\.venv\Scripts\python.exe
```

The script prints the installer SHA-256 under `dist/installer`. The installer is unsigned and creates a Start menu shortcut without granting administrative privileges. It does not bundle credential files or broker data.

Before installation, launch the staged `dist/MarketPulse/MarketPulse.exe --mock` on a Windows x64 test profile. Verify both indices, expiry changes, calculator values, restart, and clean exit. After installation, check the Start menu shortcut, repeat the mock smoke test, and test session renewal and current quotes during a verified open NSE session. Confirm uninstall removes the app and shortcut. The Windows Credential Manager item is retained across upgrades and uninstall, and can be removed with Windows Credential Manager.

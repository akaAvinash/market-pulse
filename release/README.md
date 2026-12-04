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

Kite access tokens ordinarily expire at 06:00 IST the next day. Renew from the same dialog before trading opens. The desktop includes NSE index derivatives session dates from December 4 through December 31, 2026. From December 7, the calendar provides the earlier close for expiring index contracts. The contract expiry comes from Kite's instrument master. A calendar loaded in Settings overrides the supplied dates it contains and can extend coverage. Unknown dates stay unverified and suppress rankings.

- [Kite token lifecycle](https://kite.trade/docs/connect/v3/user/#response-attributes)
- [NSE 2026 F&O holidays](https://nsearchives.nseindia.com/content/circulars/FAOP71777.pdf)
- [NSE market hours](https://betanseapi.nseindia.com/static/market-data/market-timings)
- [NSE December 7 changes and expiring-contract trading hours, questions 2 and 13](https://nsearchives.nseindia.com/web/mediaattachment/2026-11/FAQs_for_CM_and_FO_FOR_CAS_2.0_20261109152618.pdf)

## Build and verify the installer

Install or locate Inno Setup 6 on the build machine. With a reviewed integration revision and owner approval, build the per-user installer:

```powershell
.\release\build-windows.ps1 -Version 0.1.0 -Python .\.venv\Scripts\python.exe
```

The script prints the installer SHA-256 under `dist/installer`. The installer is unsigned and creates a Start menu shortcut without granting administrative privileges. It does not bundle credential files or broker data.

Before installation, launch the staged `dist/MarketPulse/MarketPulse.exe --mock` on a Windows x64 test profile. Verify both indices, expiry changes, calculator values, restart, and clean exit. After installation, check the Start menu shortcut, repeat the mock smoke test, and test session renewal and current quotes during a verified open NSE session. Confirm uninstall removes the app and shortcut. The Windows Credential Manager item is retained across upgrades and uninstall, and can be removed with Windows Credential Manager.

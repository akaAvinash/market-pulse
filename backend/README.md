# Market Pulse backend

M1 serves a deterministic, synthetic replay for NIFTY and BANK NIFTY with two expiries each. Its clock and quote timestamps are fixed to the replay. All displayed prices, dates, lot sizes and research rankings are illustrative.

## Run locally

From the repository root in PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend/requirements.txt
$env:PYTHONPATH = (Resolve-Path backend).Path
.\.venv\Scripts\python.exe -m market_pulse_backend
```

The documented launcher binds to `127.0.0.1:8765`. Set `MARKET_PULSE_PORT` in the shell to change the port. The sample environment file lists supported settings. The launcher reads the process environment.

In a second terminal:

```powershell
Invoke-RestMethod 'http://127.0.0.1:8765/api/v1/health'
Invoke-RestMethod 'http://127.0.0.1:8765/api/v1/expiries?underlying=BANKNIFTY'
Invoke-RestMethod 'http://127.0.0.1:8765/api/v1/snapshot?underlying=NIFTY'
```

Snapshots default to the nearest available replay expiry. Use the expiry list to select another replay contract. All four index/expiry snapshots share one sequence and one session ID for the lifetime of the immutable replay generation. Restarting the service creates a new session ID. Requests read the cached generation after the first successful build. Health stays available during feed errors.

Regime uses completed 5- and 15-minute bars. Candidate reasons include the ranking weights and filters. Rankings are research examples. The launcher defaults to the synthetic provider.

## Test

```powershell
$env:PYTHONPATH = (Resolve-Path backend).Path
.\.venv\Scripts\python.exe -m pytest -q backend/tests
```

## Read-only Kite mode

Use an entitled Kite Connect application and a fresh access token obtained through the owner's interactive Kite login and token exchange. See the [Kite Connect login flow](https://kite.trade/docs/connect/v3/user/#login-flow). Credentials are read from the process environment and are absent from API responses.

PowerShell 7, from the repository root:

```powershell
$env:PYTHONPATH = (Resolve-Path backend).Path
$env:KITE_API_KEY = Read-Host "Kite API key"
$env:KITE_ACCESS_TOKEN = Read-Host "Kite access token" -MaskInput
$env:MARKET_PULSE_SESSION_FILE = (Resolve-Path (Read-Host "Verified exchange session JSON path")).Path
$env:MARKET_PULSE_MODE = "LIVE"
try {
    .\.venv\Scripts\python.exe -m market_pulse_backend
} finally {
    Remove-Item Env:KITE_API_KEY, Env:KITE_ACCESS_TOKEN, Env:MARKET_PULSE_MODE, Env:MARKET_PULSE_SESSION_FILE
}
```

Use a session file outside the checkout, or point the command at a local path that contains only verified exchange session dates. A date can map to its IST open and close timestamps, or to null for a verified closed date. For example, this file uses illustrative dates:

```json
{
  "2030-01-08": ["2030-01-08T09:15:00+05:30", "2030-01-08T15:30:00+05:30"],
  "2030-01-09": null
}
```

The session file is optional. Missing dates are UNKNOWN, so the API can show timestamped quotes as STALE with rankings suppressed. The cutoff uses exchange quote timestamps. The service reads the session file at startup.

The loopback health endpoint reports the configured mode. Expiry and snapshot responses report the feed state. After startup or an expiry switch the snapshot endpoint can return a retryable 503 while the background worker loads that chain. It warms the nearest expiry for both indices, then refreshes the most recently requested expiry for each index. Quotes are paced, transport failures retain the last usable snapshot as STALE, and authorization or entitlement rejection requires restarting with an authorized session. The live configuration never falls back to synthetic data.

Owner verification during a confirmed open session:

1. Check health and confirm that `/api/v1/expiries?underlying=NIFTY` and the BANK NIFTY equivalent list the expected expiries.
2. Poll snapshots for both indices. Compare spot, expiry, strike, lot size and exchange timestamp with Kite.
3. Switch to a second expiry and verify that the snapshot identity changes once it is ready.
4. Stop the service and clear the process credentials. Report pass/fail and any discrepancies without copying account data or quote dumps into the repository.

The automated suite uses synthetic HTTP responses. A real Kite account and entitlement have yet to be verified.

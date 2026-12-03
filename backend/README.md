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

Regime uses completed 5- and 15-minute bars. Candidate reasons include the ranking weights and filters. Rankings are research examples. The live provider is planned for M2.

## Test

```powershell
$env:PYTHONPATH = (Resolve-Path backend).Path
.\.venv\Scripts\python.exe -m pytest -q backend/tests
```

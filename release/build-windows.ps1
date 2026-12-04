param(
    [Parameter(Mandatory)]
    [ValidatePattern('^\d+\.\d+\.\d+$')]
    [string]$Version,
    [string]$Python = "python",
    [string]$InnoCompiler
)

$ErrorActionPreference = 'Stop'
$Repo = Split-Path -Parent $PSScriptRoot

if (-not $InnoCompiler) {
    $command = Get-Command ISCC.exe -ErrorAction SilentlyContinue
    if (-not $command) {
        throw "Inno Setup's ISCC.exe must be available or supplied through -InnoCompiler."
    }
    $InnoCompiler = $command.Source
}

Push-Location $Repo
try {
    $ContractFixture = Join-Path $Repo "contracts/fixtures/snapshot.mock.json"
    $UiFixture = Join-Path $Repo "frontend/market_pulse/reference.mock.json"
    $Calendar = Join-Path $Repo "frontend/market_pulse/nse-sessions-2026-12.json"
    & $Python -m PyInstaller --noconfirm --windowed --onedir --noupx --name MarketPulse `
        --paths frontend --paths backend `
        --add-data "${ContractFixture}:contracts/fixtures" `
        --add-data "${UiFixture}:market_pulse" `
        --add-data "${Calendar}:market_pulse" `
        --hidden-import uvicorn.logging --hidden-import uvicorn.loops.asyncio `
        --hidden-import uvicorn.protocols.http.h11_impl --hidden-import uvicorn.lifespan.on `
        --hidden-import keyring.backends.Windows `
        --specpath build --workpath build/pyinstaller --distpath dist `
        release/desktop_entry.py
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller build failed." }

    & $InnoCompiler "/DAppVersion=$Version" release/MarketPulse.iss
    if ($LASTEXITCODE -ne 0) { throw "Inno Setup build failed." }

    Get-FileHash -Algorithm SHA256 -LiteralPath (Join-Path $Repo "dist/installer/MarketPulse-$Version-Setup.exe")
} finally {
    Pop-Location
}

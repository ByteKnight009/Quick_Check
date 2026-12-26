param(
    [ValidateSet("auto", "live", "mock")]
    [string]$Mode = "auto",
    [switch]$Install
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$BackendDir = Join-Path $RepoRoot "backend"
$FrontendDir = Join-Path $RepoRoot "frontend"

# Free stale listeners on 8000 / 5173 before booting
foreach ($port in @(8000, 5173)) {
    $conns = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue
    foreach ($owningPid in ($conns.OwningProcess | Select-Object -Unique)) {
        if ($owningPid -and $owningPid -gt 4) {
            Write-Host "[QuickCheck] Stopping existing process on port $port (PID $owningPid)..." -ForegroundColor Yellow
            & taskkill /PID $owningPid /T /F 2>$null | Out-Null
        }
    }
}

$EnvFile = Join-Path $BackendDir ".env"
$EnvExample = Join-Path $BackendDir ".env.example"
if (-not (Test-Path $EnvFile) -and (Test-Path $EnvExample)) {
    Copy-Item $EnvExample $EnvFile
    Write-Host "[QuickCheck] Created backend\.env from .env.example" -ForegroundColor Yellow
}

if ($Install) {
    Write-Host "[QuickCheck] Syncing backend dependencies..." -ForegroundColor Cyan
    Push-Location $BackendDir
    uv sync
    Pop-Location

    Write-Host "[QuickCheck] Installing frontend dependencies..." -ForegroundColor Cyan
    Push-Location $FrontendDir
    npm install
    Pop-Location
}
elseif (-not (Test-Path (Join-Path $FrontendDir "node_modules"))) {
    Write-Host "[QuickCheck] Installing frontend dependencies (first run)..." -ForegroundColor Cyan
    Push-Location $FrontendDir
    npm install
    Pop-Location
}

$prevAdapterMode = $env:ADAPTER_MODE
if ($Mode -ne "auto") {
    $env:ADAPTER_MODE = $Mode
    Write-Host "[QuickCheck] Overriding ADAPTER_MODE=$Mode for this session" -ForegroundColor Cyan
}

$backendProc = $null
$frontendProc = $null

try {
    Write-Host "[QuickCheck] Starting FastAPI + FastMCP on http://127.0.0.1:8000 ..." -ForegroundColor Green
    $backendArgs = @("run", "uvicorn", "app.main:app", "--reload", "--reload-dir", "app", "--host", "127.0.0.1", "--port", "8000")
    $backendProc = Start-Process -FilePath "uv" -ArgumentList $backendArgs -WorkingDirectory $BackendDir -NoNewWindow -PassThru

    Write-Host "[QuickCheck] Waiting for backend health check..." -ForegroundColor DarkGray
    $healthUrl = "http://127.0.0.1:8000/api/v1/health"
    $backendReady = $false
    for ($i = 0; $i -lt 20; $i++) {
        if ($backendProc.HasExited) { break }
        try {
            $resp = Invoke-WebRequest -Uri $healthUrl -UseBasicParsing -TimeoutSec 1 -ErrorAction Stop
            if ($resp.StatusCode -eq 200) {
                $backendReady = $true
                break
            }
        }
        catch {
            Start-Sleep -Milliseconds 500
        }
    }
    if (-not $backendReady -and -not $backendProc.HasExited) {
        Write-Host "[QuickCheck] Backend still starting; launching Vite anyway..." -ForegroundColor Yellow
    }

    Write-Host "[QuickCheck] Starting React + Vite on http://localhost:5173 ..." -ForegroundColor Green
    $frontendArgs = @("/c", "npm run dev")
    $frontendProc = Start-Process -FilePath "cmd.exe" -ArgumentList $frontendArgs -WorkingDirectory $FrontendDir -NoNewWindow -PassThru

    Write-Host ""
    Write-Host "==========================================" -ForegroundColor DarkGray
    Write-Host "  QuickCheck Dev Stack Running" -ForegroundColor White
    Write-Host "  UI       : http://localhost:5173" -ForegroundColor Cyan
    Write-Host "  API Docs : http://127.0.0.1:8000/docs" -ForegroundColor Cyan
    Write-Host "  MCP      : http://127.0.0.1:8000/mcp/" -ForegroundColor Cyan
    Write-Host "  Press Ctrl+C to stop both servers." -ForegroundColor Yellow
    Write-Host "==========================================" -ForegroundColor DarkGray
    Write-Host ""

    while (-not $backendProc.HasExited -and -not $frontendProc.HasExited) {
        Start-Sleep -Milliseconds 500
    }
    if ($backendProc.HasExited) {
        $backendProc.Refresh()
        Write-Host "[QuickCheck] Backend exited first (PID $($backendProc.Id), ExitCode $($backendProc.ExitCode))" -ForegroundColor Red
    }
    if ($frontendProc.HasExited) {
        $frontendProc.Refresh()
        Write-Host "[QuickCheck] Frontend exited first (PID $($frontendProc.Id), ExitCode $($frontendProc.ExitCode))" -ForegroundColor Red
    }
}
finally {
    Write-Host ""
    Write-Host "[QuickCheck] Stopping dev servers..." -ForegroundColor Yellow
    foreach ($proc in @($frontendProc, $backendProc)) {
        if ($null -ne $proc -and -not $proc.HasExited) {
            & taskkill /PID $proc.Id /T /F 2>$null | Out-Null
        }
    }
    if ($Mode -ne "auto") {
        if ($null -eq $prevAdapterMode) {
            Remove-Item Env:ADAPTER_MODE -ErrorAction SilentlyContinue
        }
        else {
            $env:ADAPTER_MODE = $prevAdapterMode
        }
    }
    Write-Host "[QuickCheck] Stopped." -ForegroundColor Green
}
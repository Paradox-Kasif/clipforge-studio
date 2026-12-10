<#
.SYNOPSIS
    One-click launcher for ClipForge Studio (Backend + Frontend).
#>
param(
    [switch]$DevMode
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$VenvPython = Join-Path $Root "backend\.venv\Scripts\python.exe"
$DistIndex = Join-Path $Root "frontend\dist\index.html"

if (-not (Test-Path $VenvPython)) {
    Write-Host "Creating Python virtual environment and installing backend packages..." -ForegroundColor Cyan
    python -m venv (Join-Path $Root "backend\.venv")
    & (Join-Path $Root "backend\.venv\Scripts\pip.exe") install -r (Join-Path $Root "backend\requirements.txt")
}

if ($DevMode -or -not (Test-Path $DistIndex)) {
    Write-Host "Starting ClipForge in Dev Mode (Backend :8000 + Vite :5173)..." -ForegroundColor Cyan
    $backendJob = Start-Process -FilePath $VenvPython -ArgumentList "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8000", "--reload" -WorkingDirectory (Join-Path $Root "backend") -PassThru
    try {
        Start-Sleep -Seconds 2
        Start-Process "http://127.0.0.1:5173"
        Push-Location (Join-Path $Root "frontend")
        npm run dev
    }
    finally {
        Pop-Location
        if ($backendJob -and -not $backendJob.HasExited) {
            Stop-Process -Id $backendJob.Id -Force -ErrorAction SilentlyContinue
        }
    }
}
else {
    Write-Host "Starting ClipForge Studio at http://127.0.0.1:8000 ..." -ForegroundColor Green
    Start-Job -ScriptBlock { Start-Sleep -Seconds 2; Start-Process "http://127.0.0.1:8000" } | Out-Null
    Push-Location (Join-Path $Root "backend")
    try {
        & $VenvPython -m uvicorn app.main:app --host 127.0.0.1 --port 8000
    }
    finally {
        Pop-Location
    }
}

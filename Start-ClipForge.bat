@echo off
setlocal enabledelayedexpansion
title ClipForge Studio

set "ROOT=%~dp0"
if "%ROOT:~-1%"=="\" set "ROOT=%ROOT:~0,-1%"
set "VENV_PY=%ROOT%\backend\.venv\Scripts\python.exe"
set "DIST_HTML=%ROOT%\frontend\dist\index.html"

echo ============================================================
echo   ClipForge Studio - Automated 9:16 Shorts ^& Reels Pipeline
echo ============================================================
echo.

if not exist "%VENV_PY%" (
    echo [1/3] Creating Python virtual environment and installing dependencies...
    python -m venv "%ROOT%\backend\.venv"
    if errorlevel 1 (
        echo ERROR: Could not create Python venv. Make sure Python 3.12 is installed.
        pause
        exit /b 1
    )
    "%ROOT%\backend\.venv\Scripts\pip.exe" install -r "%ROOT%\backend\requirements.txt"
    if errorlevel 1 (
        echo ERROR: Failed to install backend requirements.
        pause
        exit /b 1
    )
)

if not exist "%DIST_HTML%" (
    echo [2/3] Building ClipForge Studio frontend...
    pushd "%ROOT%\frontend"
    call npm install
    call npm run build
    popd
    if errorlevel 1 (
        echo ERROR: Failed to build frontend.
        pause
        exit /b 1
    )
)

:: Check if ClipForge is already running on port 8000
netstat -ano | findstr /R /C:":8000 .*LISTENING" >nul 2>&1
if %errorlevel%==0 (
    echo ClipForge Studio is already running at http://127.0.0.1:8000
    start "" "http://127.0.0.1:8000"
    exit /b 0
)

echo [3/3] Starting ClipForge Studio server on http://127.0.0.1:8000 ...
echo Keep this window open while streaming/clipping. Press Ctrl+C to stop.
echo.

:: Open browser automatically after 2 seconds
start "" /b cmd /c "timeout /t 2 /nobreak >nul && start http://127.0.0.1:8000"

pushd "%ROOT%\backend"
"%VENV_PY%" -m uvicorn app.main:app --host 127.0.0.1 --port 8000
set "EXIT_CODE=%errorlevel%"
popd

if not "%EXIT_CODE%"=="0" (
    echo.
    echo ClipForge exited with error code %EXIT_CODE%.
    pause
)
endlocal

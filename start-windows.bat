@echo off
setlocal
cd /d "%~dp0"

echo ==================================================
echo   HomeLAN Suite - Non-Invasive Storage, Media ^& WOL
echo ==================================================

if not exist ".venv\Scripts\python.exe" (
    echo [1/2] Creating Python virtual environment...
    python -m venv .venv
    if errorlevel 1 (
        echo ERROR: Python 3.10+ is required. Install from https://python.org or Microsoft Store.
        pause
        exit /b 1
    )
    echo [2/2] Installing lightweight dependencies...
    ".venv\Scripts\python.exe" -m pip install --upgrade pip
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt
)

if exist ".git" (
    where git >nul 2>&1
    if not errorlevel 1 (
        echo Checking for updates from GitHub...
        git pull --ff-only >nul 2>&1
    )
)

".venv\Scripts\python.exe" -m backend.run
pause

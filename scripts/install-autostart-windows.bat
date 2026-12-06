@echo off
setlocal
cd /d "%~dp0"

:: Auto-elevate to Administrator (UAC prompt once)
net session >nul 2>&1
if %errorlevel% neq 0 (
    echo Requesting Administrator privileges to install HomeLAN Boot Auto-Start...
    powershell -NoProfile -ExecutionPolicy Bypass -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
    exit /b 0
)

powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install-autostart-windows.ps1"
echo.
pause

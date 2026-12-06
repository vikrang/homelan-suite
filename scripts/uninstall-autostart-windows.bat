@echo off
setlocal
cd /d "%~dp0"

net session >nul 2>&1
if %errorlevel% neq 0 (
    echo Requesting Administrator privileges to uninstall HomeLAN Boot Auto-Start...
    powershell -NoProfile -ExecutionPolicy Bypass -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
    exit /b 0
)

powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "Stop-ScheduledTask -TaskName 'HomeLANSuite-Boot' -ErrorAction SilentlyContinue; ^
   Unregister-ScheduledTask -TaskName 'HomeLANSuite-Boot' -Confirm:$false -ErrorAction SilentlyContinue; ^
   Stop-ScheduledTask -TaskName 'HomeLANSuite' -ErrorAction SilentlyContinue; ^
   Unregister-ScheduledTask -TaskName 'HomeLANSuite' -Confirm:$false -ErrorAction SilentlyContinue; ^
   Write-Host 'Removed HomeLAN Suite boot auto-start task.' -ForegroundColor Green"
echo.
pause

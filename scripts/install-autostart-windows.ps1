<#
.SYNOPSIS
  1-Click Windows Boot Auto-Start Installer for HomeLAN Suite + Custom .py Scripts.
  - Creates .venv if missing
  - Opens Windows Firewall (TCP 8095 + UDP 8091) across LAN profiles
  - Enables Ethernet Wake-on-LAN & disables Fast Startup
  - Registers SYSTEM Startup Task `HomeLANSuite-Boot` (runs at boot BEFORE login!)
  - Starts the service immediately and verifies http://127.0.0.1:8095/api/info
#>

param(
    [int]$Port = 8095
)

$ErrorActionPreference = "Continue"
$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$TaskName = "HomeLANSuite-Boot"

Write-Host "==========================================================" -ForegroundColor Cyan
Write-Host "  HomeLAN Suite - Boot Auto-Start Installer (Windows)" -ForegroundColor Cyan
Write-Host "==========================================================" -ForegroundColor Cyan
Write-Host "Project: $ProjectRoot" -ForegroundColor Gray

# 0. Pull latest updates if this folder is a Git checkout (offline-safe)
if ((Test-Path (Join-Path $ProjectRoot ".git")) -and (Get-Command git -ErrorAction SilentlyContinue)) {
    Write-Host "`n[0/5] Checking GitHub for latest HomeLAN Suite files..." -ForegroundColor Yellow
    Push-Location $ProjectRoot
    git pull --ff-only 2>$null
    Pop-Location
}

# 1. Ensure virtual environment exists and dependencies are up to date
$PythonExe = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
$PythonwExe = Join-Path $ProjectRoot ".venv\Scripts\pythonw.exe"

if (-not (Test-Path $PythonExe)) {
    Write-Host "`n[1/5] Creating Python .venv and installing dependencies..." -ForegroundColor Yellow
    Push-Location $ProjectRoot
    python -m venv .venv
    & $PythonExe -m pip install --upgrade pip
    & $PythonExe -m pip install -r requirements.txt
    Pop-Location
} else {
    Write-Host "`n[1/5] Python .venv found — verifying latest dependencies..." -ForegroundColor Green
    Push-Location $ProjectRoot
    & $PythonExe -m pip install -q -r requirements.txt
    Pop-Location
}

if (-not (Test-Path $PythonExe)) {
    Write-Error "Could not locate $PythonExe. Install Python 3.10+ and retry."
    exit 1
}

$RunnerExe = if (Test-Path $PythonwExe) { $PythonwExe } else { $PythonExe }

# 2. Firewall rules (Private, Domain, Public so Wi-Fi profile switches never block your phone)
Write-Host "`n[2/5] Configuring Windows Firewall (TCP $Port + UDP 8091 + UDP 1900 UPnP/DLNA)..." -ForegroundColor Yellow
Remove-NetFirewallRule -DisplayName "HomeLAN Suite Web UI" -ErrorAction SilentlyContinue | Out-Null
Remove-NetFirewallRule -DisplayName "HomeLAN Suite Peer Discovery" -ErrorAction SilentlyContinue | Out-Null
Remove-NetFirewallRule -DisplayName "HomeLAN Suite UPnP SSDP" -ErrorAction SilentlyContinue | Out-Null
New-NetFirewallRule -DisplayName "HomeLAN Suite Web UI" -Direction Inbound -Protocol TCP -LocalPort $Port -Profile Any -Action Allow | Out-Null
New-NetFirewallRule -DisplayName "HomeLAN Suite Peer Discovery" -Direction Inbound -Protocol UDP -LocalPort 8091 -Profile Any -Action Allow | Out-Null
New-NetFirewallRule -DisplayName "HomeLAN Suite UPnP SSDP" -Direction Inbound -Protocol UDP -LocalPort 1900 -Profile Any -Action Allow | Out-Null
Write-Host "  OK: Firewall open for HomeLAN Suite on port $Port, UDP 8091 & UDP 1900 (UPnP/DLNA)." -ForegroundColor Green

# 3. Enable WOL on active Ethernet adapters + Disable Fast Startup
Write-Host "`n[3/5] Enabling Wake-on-LAN & disabling Windows Fast Startup..." -ForegroundColor Yellow
$adapters = Get-NetAdapter | Where-Object { $_.Status -eq "Up" -and $_.PhysicalMediaType -match "802\.3|Ethernet" }
foreach ($nic in $adapters) {
    Write-Host "  NIC: $($nic.Name) ($($nic.MacAddress))"
    Set-NetAdapterAdvancedProperty -Name $nic.Name -RegistryKeyword "*WakeOnMagicPacket" -RegistryValue 1 -ErrorAction SilentlyContinue
    Set-NetAdapterAdvancedProperty -Name $nic.Name -RegistryKeyword "*EEE" -RegistryValue 0 -ErrorAction SilentlyContinue
    Enable-NetAdapterPowerManagement -Name $nic.Name -WakeOnMagicPacket -ErrorAction SilentlyContinue
}
reg add "HKLM\SYSTEM\CurrentControlSet\Control\Session Manager\Power" /v HiberbootEnabled /t REG_DWORD /d 0 /f | Out-Null
Write-Host "  OK: Ethernet WOL configured & Fast Startup disabled." -ForegroundColor Green

# 4. Register SYSTEM AtStartup Scheduled Task running boot_supervisor.py
Write-Host "`n[4/5] Registering Boot Auto-Start Scheduled Task '$TaskName'..." -ForegroundColor Yellow
$Action = New-ScheduledTaskAction -Execute $RunnerExe -Argument "-m backend.boot_supervisor" -WorkingDirectory $ProjectRoot
$Trigger = New-ScheduledTaskTrigger -AtStartup
$Settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit (New-TimeSpan -Seconds 0) `
    -RestartCount 99 `
    -RestartInterval (New-TimeSpan -Minutes 1) `
    -MultipleInstances IgnoreNew

# Remove legacy task name if present
Unregister-ScheduledTask -TaskName "HomeLANSuite" -Confirm:$false -ErrorAction SilentlyContinue | Out-Null
Register-ScheduledTask `
    -TaskName $TaskName `
    -Action $Action `
    -Trigger $Trigger `
    -Settings $Settings `
    -User "SYSTEM" `
    -RunLevel Highest `
    -Description "Auto-starts HomeLAN Suite and custom Python scripts in scripts/autostart_py/ on Windows boot." `
    -Force | Out-Null

Write-Host "  OK: Task '$TaskName' registered (runs at boot BEFORE Windows login)." -ForegroundColor Green

# 5. Restart cleanly & verify
Write-Host "`n[5/5] Restarting HomeLAN Suite now and verifying..." -ForegroundColor Yellow
Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue | Out-Null
Get-CimInstance Win32_Process -Filter "Name='pythonw.exe' OR Name='python.exe'" -ErrorAction SilentlyContinue |
    Where-Object { $_.CommandLine -match 'backend\.(boot_supervisor|run)' } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
Start-Sleep -Seconds 1
Start-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue

$ok = $false
for ($i = 0; $i -lt 10; $i++) {
    Start-Sleep -Seconds 1
    try {
        $resp = Invoke-RestMethod -Uri "http://127.0.0.1:$Port/api/info" -TimeoutSec 2
        if ($resp.node.node_name) {
            Write-Host "  LIVE: HomeLAN Suite '$($resp.node.node_name)' is running at http://$($resp.node.ip):$($resp.node.port)" -ForegroundColor Green
            $ok = $true
            break
        }
    } catch {}
}

if (-not $ok) {
    Write-Warning "Task started, still warming up. Check logs in $ProjectRoot\data\logs\boot-supervisor.log"
}

Write-Host "`nTip: Drop any extra .py scripts into:" -ForegroundColor Cyan
Write-Host "  $ProjectRoot\scripts\autostart_py\" -ForegroundColor White
Write-Host "or list their paths in scripts\autostart_scripts.txt to auto-start them on boot too!" -ForegroundColor Cyan

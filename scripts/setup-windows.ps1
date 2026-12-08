<#
.SYNOPSIS
  Non-invasive Windows setup helper for HomeLAN Suite.
  Configures Firewall, Ethernet Wake-on-LAN, 7-Zip (for RAR/7z/ISO),
  optional auto-start on boot, and optional Jellyfin / Tailscale.

.USAGE
  Right-click PowerShell -> Run as Administrator, then:
  powershell -ExecutionPolicy Bypass -File .\scripts\setup-windows.ps1
#>

param(
    [switch]$Install7Zip = $true,
    [switch]$EnableWOL = $true,
    [switch]$InstallAutoStart = $false,
    [switch]$InstallJellyfin = $false,
    [switch]$InstallTailscale = $false,
    [int]$Port = 8095
)

$ErrorActionPreference = "Continue"
$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path

Write-Host "===============================================" -ForegroundColor Cyan
Write-Host "  HomeLAN Suite - Windows Setup Helper" -ForegroundColor Cyan
Write-Host "===============================================" -ForegroundColor Cyan

if ((Test-Path (Join-Path $ProjectRoot ".git")) -and (Get-Command git -ErrorAction SilentlyContinue)) {
    Write-Host "`n[0/5] Checking GitHub for latest HomeLAN Suite files..." -ForegroundColor Yellow
    Push-Location $ProjectRoot
    git pull --ff-only 2>$null
    Pop-Location
}

# Check Admin
$isAdmin = ([Security.Principal.WindowsPrincipal] [Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin) {
    Write-Warning "Not running as Administrator. Firewall, WOL NIC tuning, and Boot Task require Admin rights."
}

# 1. Firewall Rules (All Profiles so Private/Public Windows Wi-Fi/Ethernet both work on home LAN)
if ($isAdmin) {
    Write-Host "`n[1/5] Opening Windows Firewall for HomeLAN (TCP $Port, 8090 + UDP 8091, 1900 DLNA)..." -ForegroundColor Yellow
    Remove-NetFirewallRule -DisplayName "HomeLAN Suite*" -ErrorAction SilentlyContinue
    New-NetFirewallRule -DisplayName "HomeLAN Suite Web UI" -Direction Inbound -Protocol TCP -LocalPort $Port,8090 -Profile Any -Action Allow -ErrorAction SilentlyContinue | Out-Null
    New-NetFirewallRule -DisplayName "HomeLAN Suite Peer Discovery" -Direction Inbound -Protocol UDP -LocalPort 8091 -Profile Any -Action Allow -ErrorAction SilentlyContinue | Out-Null
    New-NetFirewallRule -DisplayName "HomeLAN Suite DLNA SSDP" -Direction Inbound -Protocol UDP -LocalPort 1900 -Profile Any -Action Allow -ErrorAction SilentlyContinue | Out-Null
    Write-Host "  OK: Firewall rules configured for TCP $Port/8090 and UDP 8091/1900." -ForegroundColor Green
}

# 2. Enable Wake-on-LAN on active Ethernet adapters + Disable Fast Startup
if ($EnableWOL -and $isAdmin) {
    Write-Host "`n[2/5] Enabling Wake-on-LAN on Ethernet adapters..." -ForegroundColor Yellow
    $adapters = Get-NetAdapter | Where-Object { $_.Status -eq "Up" -and $_.PhysicalMediaType -match "802\.3|Ethernet" }
    foreach ($nic in $adapters) {
        Write-Host "  Configuring NIC: $($nic.Name) ($($nic.MacAddress))"
        Set-NetAdapterAdvancedProperty -Name $nic.Name -RegistryKeyword "*WakeOnMagicPacket" -RegistryValue 1 -ErrorAction SilentlyContinue
        Set-NetAdapterAdvancedProperty -Name $nic.Name -RegistryKeyword "*EEE" -RegistryValue 0 -ErrorAction SilentlyContinue
        Enable-NetAdapterPowerManagement -Name $nic.Name -WakeOnMagicPacket -ErrorAction SilentlyContinue
    }
    # Disable Windows Fast Startup (Hybrid Shutdown) which prevents WOL from S5 power-off
    reg add "HKLM\SYSTEM\CurrentControlSet\Control\Session Manager\Power" /v HiberbootEnabled /t REG_DWORD /d 0 /f | Out-Null
    Write-Host "  OK: WOL enabled & Fast Startup disabled (ensure BIOS/UEFI Wake-on-LAN is also ON)." -ForegroundColor Green
}

# 3. Install 7-Zip for full archive support (.7z, .rar, .iso, password archives)
if ($Install7Zip) {
    Write-Host "`n[3/5] Checking 7-Zip..." -ForegroundColor Yellow
    if (Test-Path "C:\Program Files\7-Zip\7z.exe") {
        Write-Host "  OK: 7-Zip is already installed." -ForegroundColor Green
    } else {
        Write-Host "  Installing 7-Zip via winget..."
        winget install --id 7zip.7zip -e --silent --accept-package-agreements --accept-source-agreements
    }
}

# 4. Optional Auto-Start on Boot (so waking PC via WOL brings HomeLAN online immediately!)
if ($InstallAutoStart -and $isAdmin) {
    Write-Host "`n[4/5] Registering HomeLAN Suite Scheduled Task (Start at Boot)..." -ForegroundColor Yellow
    $PythonExe = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
    if (-not (Test-Path $PythonExe)) {
        Write-Warning "  .venv not found yet. Run start-windows.bat once first, then re-run with -InstallAutoStart."
    } else {
        $Action = New-ScheduledTaskAction -Execute $PythonExe -Argument "-m backend.run --no-open" -WorkingDirectory $ProjectRoot
        $Trigger = New-ScheduledTaskTrigger -AtStartup
        $Settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1)
        Register-ScheduledTask -TaskName "HomeLANSuite" -Action $Action -Trigger $Trigger -Settings $Settings -User "SYSTEM" -RunLevel Highest -Force | Out-Null
        Write-Host "  OK: HomeLANSuite will auto-start on boot even before Windows login!" -ForegroundColor Green
    }
} else {
    Write-Host "`n[4/5] Tip: Re-run with -InstallAutoStart to start HomeLAN automatically on WOL boot." -ForegroundColor Gray
}

# 5. Optional Hybrid Add-ons: Jellyfin & Tailscale
Write-Host "`n[5/5] Optional Add-ons (Jellyfin Media Server / Tailscale Mesh VPN)..." -ForegroundColor Yellow
if ($InstallJellyfin) {
    Write-Host "  Installing Jellyfin Server via winget..."
    winget install --id Jellyfin.Server -e --accept-package-agreements --accept-source-agreements
}
if ($InstallTailscale) {
    Write-Host "  Installing Tailscale via winget..."
    winget install --id Tailscale.Tailscale -e --accept-package-agreements --accept-source-agreements
}
if (-not $InstallJellyfin -and -not $InstallTailscale) {
    Write-Host "  Skipped (pass -InstallJellyfin and/or -InstallTailscale anytime to install them)." -ForegroundColor Gray
}

Write-Host "`nDone! Launch HomeLAN Suite using start-windows.bat" -ForegroundColor Cyan

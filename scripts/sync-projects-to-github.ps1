<#
.SYNOPSIS
  Initialize, commit, create private GitHub repos under 'vikrang', and push all project folders
  across Antigravity scratch, C:\ projects (latest DeepTrack, PulseDeck, etc.), and qoder backup.
  Deduplicates by priority (scratch & C:\ win over older qoder backup copies) and generates
  clone-all-windows.ps1 + clone-all-linux.sh for Desktop 2 & laptops!

.USAGE
  powershell -ExecutionPolicy Bypass -File C:\Users\r_vik\.gemini\antigravity\scratch\sync-projects-to-github.ps1
#>

param(
    [string]$GitHubUser = "vikrang",
    [string[]]$PriorityFolders = @(
        "C:\Users\r_vik\.gemini\antigravity\scratch\homelan-suite",
        "C:\Users\r_vik\.gemini\antigravity\scratch\cpr-scanner",
        "C:\CardWise",
        "C:\Chatgpt",
        "C:\DeepTrack",
        "C:\Fusion setup",
        "C:\gemini",
        "C:\Github copilot engine",
        "C:\Homedrive",
        "C:\HomeDrive full",
        "C:\HomeNAS",
        "C:\india-ds-scanner",
        "C:\NSE Dashboard",
        "C:\NSE-Scanner-Final",
        "C:\PulseDeck",
        "C:\Upstox_NSE50",
        "C:\Upstox_NSE500_Momentum_Terminal"
    ),
    [string[]]$BackupParentDirs = @(
        "C:\Users\r_vik\Desktop",
        "C:\Users\r_vik\Documents\qoder backup"
    ),
    [switch]$DryRun = $false
)

$ErrorActionPreference = "Continue"

# Locate gh CLI (even if PATH hasn't refreshed in current terminal)
$gh = (Get-Command gh -ErrorAction SilentlyContinue).Source
if (-not $gh -and (Test-Path "$env:LOCALAPPDATA\Programs\gh\bin\gh.exe")) { $gh = "$env:LOCALAPPDATA\Programs\gh\bin\gh.exe" }
if (-not $gh -and (Test-Path "C:\Program Files\GitHub CLI\gh.exe")) { $gh = "C:\Program Files\GitHub CLI\gh.exe" }
if (-not $gh -and -not $DryRun) {
    Write-Error "GitHub CLI (gh) not found. Install first via: winget install --id GitHub.cli -e"
    exit 1
}

if (-not $DryRun) {
    & $gh auth status 2>$null
    if ($LASTEXITCODE -ne 0) {
        Write-Host "Signing you into GitHub CLI (a browser login tab will open)..." -ForegroundColor Yellow
        & $gh auth login --hostname github.com --git-protocol https --web
        if ($LASTEXITCODE -ne 0) { exit 1 }
    }
    & $gh auth setup-git 2>$null
}

$DefaultGitIgnore = @"
# Python
.venv/
venv/
__pycache__/
*.py[cod]
*.egg-info/

# Node / Web
node_modules/
.next/
dist/
build/

# Android / Gradle
.gradle/
.kotlin/
**/build/
local.properties
*.apk

# Local secrets, databases, caches & large archives
.env
.env.local
*.log
*.db
*.sqlite*
*.zip
*.7z
*.rar
*.exe
*.msi

# OS / IDE
.DS_Store
Thumbs.db
.vscode/
.idea/
"@

# Build deduplicated ordered list: PriorityFolders win over older BackupParentDirs copies!
$SeenRepoKeys = @{}
$Targets = New-Object System.Collections.Generic.List[object]

function Add-ProjectFolder([string]$FolderPath, [string]$SourceLabel) {
    if (-not (Test-Path $FolderPath -PathType Container)) { return }
    $item = Get-Item $FolderPath
    $repoName = ($item.Name -replace '[^A-Za-z0-9._-]+', '-').Trim('-')
    if (-not $repoName) { return }
    $key = $repoName.ToLower()
    if ($SeenRepoKeys.ContainsKey($key)) {
        Write-Host "  [Skip older duplicate] $($item.FullName) (using $($SeenRepoKeys[$key]))" -ForegroundColor DarkGray
        return
    }
    $SeenRepoKeys[$key] = $item.FullName
    $Targets.Add([PSCustomObject]@{ Path = $item.FullName; Name = $item.Name; Repo = $repoName; Source = $SourceLabel })
}

foreach ($pf in $PriorityFolders) { Add-ProjectFolder $pf "primary" }
foreach ($bdir in $BackupParentDirs) {
    if (Test-Path $bdir -PathType Container) {
        $label = if ($bdir -match "Desktop") { "desktop" } else { "qoder-backup" }
        Get-ChildItem $bdir -Directory | ForEach-Object {
            if ($_.Name -notmatch '^(\.|__pycache__|New folder$)') {
                $hasAny = (Get-ChildItem $_.FullName -ErrorAction SilentlyContinue | Select-Object -First 1)
                if ($hasAny) { Add-ProjectFolder $_.FullName $label }
            }
        }
    }
}

Write-Host "`nFound $($Targets.Count) unique project(s) to sync to GitHub ($GitHubUser):" -ForegroundColor Cyan
$Targets | Format-Table Repo, Source, Path -AutoSize

if ($DryRun) {
    Write-Host "DryRun enabled — no changes pushed." -ForegroundColor Yellow
    exit 0
}

$SyncedRepos = @()

foreach ($t in $Targets) {
    $fullRepo = "$GitHubUser/$($t.Repo)"
    Write-Host "`n==============================================" -ForegroundColor Cyan
    Write-Host "  $($t.Name)  ->  https://github.com/$fullRepo (private)" -ForegroundColor Cyan
    Write-Host "==============================================" -ForegroundColor Cyan

    Push-Location $t.Path
    try {
        if (-not (Test-Path ".gitignore")) {
            Set-Content -Path ".gitignore" -Value $DefaultGitIgnore -Encoding UTF8
        }
        if (-not (Test-Path ".git")) {
            git init -b main | Out-Null
        }
        git config user.name $GitHubUser
        git config user.email "$GitHubUser@users.noreply.github.com"

        git add .
        $hasCommit = $false
        git rev-parse --verify HEAD 2>$null | Out-Null
        if ($LASTEXITCODE -eq 0) { $hasCommit = $true }

        $status = git status --porcelain
        if ($status -or -not $hasCommit) {
            git commit -m "Sync $($t.Name)" --allow-empty | Out-Null
        }

        & $gh repo view $fullRepo 2>$null | Out-Null
        if ($LASTEXITCODE -ne 0) {
            Write-Host "  Creating private repo $fullRepo and pushing..." -ForegroundColor Yellow
            & $gh repo create $fullRepo --private --source . --remote origin --push
        } else {
            git remote remove origin 2>$null
            git remote add origin "https://github.com/$fullRepo.git"
            git push -u origin main
        }

        if ($LASTEXITCODE -eq 0) {
            Write-Host "  OK: Synced $fullRepo" -ForegroundColor Green
            $SyncedRepos += $t.Repo
        } else {
            Write-Warning "  Failed pushing $fullRepo (check output above)"
        }
    } finally {
        Pop-Location
    }
}

if ($SyncedRepos.Count -gt 0) {
    $outDir = Split-Path -Parent $MyInvocation.MyCommand.Path
    $psLines = @(
        "# Run on Desktop 2 / Windows Laptop to clone or pull ALL $($SyncedRepos.Count) private repos:",
        'param([string]$TargetDir = "$env:USERPROFILE\Projects")',
        'New-Item -ItemType Directory -Force -Path $TargetDir | Out-Null',
        'Set-Location $TargetDir'
    )
    $shLines = @(
        "#!/usr/bin/env bash",
        "# Run on Linux laptop/desktop to clone or pull ALL $($SyncedRepos.Count) private repos:",
        'TARGET_DIR="${1:-$HOME/projects}"',
        'mkdir -p "$TARGET_DIR" && cd "$TARGET_DIR"'
    )
    foreach ($r in ($SyncedRepos | Sort-Object -Unique)) {
        $psLines += "if (Test-Path `"$r`") { Write-Host 'Pulling $r...'; git -C `"$r`" pull } else { Write-Host 'Cloning $r...'; git clone `"https://github.com/$GitHubUser/$r.git`" }"
        $shLines += "if [ -d `"$r`" ]; then echo 'Pulling $r...'; git -C `"$r`" pull; else echo 'Cloning $r...'; git clone `"https://github.com/$GitHubUser/$r.git`"; fi"
    }
    Set-Content -Path (Join-Path $outDir "clone-all-windows.ps1") -Value ($psLines -join "`r`n") -Encoding UTF8
    Set-Content -Path (Join-Path $outDir "clone-all-linux.sh") -Value ($shLines -join "`n") -Encoding UTF8
    Write-Host "`nDone! Synced $($SyncedRepos.Count) repos and generated clone-all-windows.ps1 & clone-all-linux.sh in $outDir" -ForegroundColor Green
}

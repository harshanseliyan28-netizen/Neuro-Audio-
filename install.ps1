<#
.SYNOPSIS
    Installs Neuro Audio CLI for Windows PowerShell.
.DESCRIPTION
    Run from any PowerShell window:
        irm https://raw.githubusercontent.com/harshanseliyan28-netizen/Neuro-Audio-/main/install.ps1 | iex
    Or locally from a cloned repo:
        .\install.ps1
#>

$ErrorActionPreference = "Stop"

$RepoOwner = "harshanseliyan28-netizen"
$RepoName = "Neuro-Audio-"
$Branch = "main"
$InstallRoot = Join-Path $env:LOCALAPPDATA "NeuroAudioCLI"
$VenvDir = Join-Path $InstallRoot ".venv"
$VenvScripts = Join-Path $VenvDir "Scripts"
$VenvPython = Join-Path $VenvScripts "python.exe"
$VenvPip = Join-Path $VenvScripts "pip.exe"

Write-Host ""
Write-Host "  ==========================================" -ForegroundColor Cyan
Write-Host "       NEURO AUDIO CLI - INSTALLER" -ForegroundColor Cyan
Write-Host "       Extract audio. Keep what matters." -ForegroundColor DarkGray
Write-Host "  ==========================================" -ForegroundColor Cyan
Write-Host ""

function Find-PythonCommand {
    foreach ($candidate in @("python", "python3", "py")) {
        $cmd = Get-Command $candidate -ErrorAction SilentlyContinue
        if (-not $cmd) { continue }
        try {
            $verArgs = if ($candidate -eq "py") { @("-3", "-c", "import sys; print(f'{sys.version_info[0]}.{sys.version_info[1]}')") } else { @("-c", "import sys; print(f'{sys.version_info[0]}.{sys.version_info[1]}')") }
            $verText = (& $cmd.Source @verArgs 2>$null).Trim()
            if ($verText -match "^(\d+)\.(\d+)$") {
                $maj = [int]$Matches[1]
                $min = [int]$Matches[2]
                if ($maj -gt 3 -or ($maj -eq 3 -and $min -ge 10)) {
                    return @{ Exe = $cmd.Source; Args = $(if ($candidate -eq "py") { @("-3") } else { @() }); Version = $verText }
                }
            }
        } catch { }
    }
    return $null
}

function Find-Ffmpeg {
    if (Get-Command "ffmpeg" -ErrorAction SilentlyContinue) { return $true }
    $wingetDir = Join-Path $env:LOCALAPPDATA "Microsoft\WinGet\Packages"
    if (Test-Path $wingetDir) {
        $hit = Get-ChildItem -Path $wingetDir -Filter "ffmpeg.exe" -Recurse -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($hit) { return $true }
    }
    return $false
}

function Refresh-SessionPath {
    $machinePath = [Environment]::GetEnvironmentVariable("Path", "Machine")
    $userPath = [Environment]::GetEnvironmentVariable("Path", "User")
    $env:PATH = "$userPath;$machinePath"
}

# 1. Ensure Python 3.10+
$pythonInfo = Find-PythonCommand
if (-not $pythonInfo) {
    Write-Host "  [1/4] Python 3.10+ not found. Attempting install via winget..." -ForegroundColor Yellow
    if (Get-Command "winget" -ErrorAction SilentlyContinue) {
        winget install -e --id Python.Python.3.12 --accept-package-agreements --accept-source-agreements
        Refresh-SessionPath
        $pythonInfo = Find-PythonCommand
    }
    if (-not $pythonInfo) {
        Write-Host "  [ERROR] Python 3.10+ is required. Install it from https://www.python.org/downloads/ and re-run." -ForegroundColor Red
        return
    }
}
Write-Host "  [1/4] Python $($pythonInfo.Version) detected." -ForegroundColor Green

# 2. Ensure FFmpeg
if (-not (Find-Ffmpeg)) {
    Write-Host "  [2/4] FFmpeg not found. Attempting install via winget..." -ForegroundColor Yellow
    if (Get-Command "winget" -ErrorAction SilentlyContinue) {
        winget install -e --id Gyan.FFmpeg --accept-package-agreements --accept-source-agreements
        Refresh-SessionPath
    }
    if (Find-Ffmpeg) {
        Write-Host "  [2/4] FFmpeg installed." -ForegroundColor Green
    } else {
        Write-Host "  [WARN] FFmpeg could not be installed automatically. Run: winget install Gyan.FFmpeg" -ForegroundColor Yellow
    }
} else {
    Write-Host "  [2/4] FFmpeg detected." -ForegroundColor Green
}

# 3. Create venv and install neuro-audio-cli
Write-Host "  [3/4] Setting up Neuro Audio CLI in $InstallRoot ..." -ForegroundColor Cyan
New-Item -ItemType Directory -Force -Path $InstallRoot | Out-Null

if (-not (Test-Path $VenvPython)) {
    $venvArgs = @($pythonInfo.Args) + @("-m", "venv", $VenvDir)
    & $pythonInfo.Exe @venvArgs
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to create Python virtual environment at $VenvDir."
    }
}

& $VenvPython -m pip install --upgrade pip --quiet

$localCliDir = $null
if ($PSScriptRoot) {
    $candidate = Join-Path $PSScriptRoot "cli"
    if (Test-Path (Join-Path $candidate "pyproject.toml")) {
        $localCliDir = $candidate
    }
}

if ($localCliDir) {
    Write-Host "        Installing from local folder: $localCliDir" -ForegroundColor DarkGray
    & $VenvPip install --upgrade $localCliDir
    if ($LASTEXITCODE -ne 0) {
        throw "pip install failed for local package $localCliDir."
    }
} else {
    $zipUrl = "https://github.com/$RepoOwner/$RepoName/archive/refs/heads/$Branch.zip"
    $tmpRoot = Join-Path $env:TEMP ("neuro-audio-install-" + [guid]::NewGuid().ToString("N"))
    $zipPath = Join-Path $tmpRoot "repo.zip"
    try {
        New-Item -ItemType Directory -Force -Path $tmpRoot | Out-Null
        Write-Host "        Downloading Neuro Audio CLI from GitHub..." -ForegroundColor DarkGray
        Invoke-WebRequest -Uri $zipUrl -OutFile $zipPath -UseBasicParsing
        Expand-Archive -Path $zipPath -DestinationPath $tmpRoot -Force
        $extractedCli = Get-ChildItem -Path $tmpRoot -Directory | ForEach-Object { Join-Path $_.FullName "cli" } | Where-Object { Test-Path (Join-Path $_ "pyproject.toml") } | Select-Object -First 1
        if (-not $extractedCli) {
            throw "Could not find cli/pyproject.toml in downloaded archive."
        }
        & $VenvPip install --upgrade $extractedCli
        if ($LASTEXITCODE -ne 0) {
            throw "pip install failed."
        }
    } finally {
        if (Test-Path $tmpRoot) {
            Remove-Item -Path $tmpRoot -Recurse -Force -ErrorAction SilentlyContinue
        }
    }
}

# 4. Add Scripts folder to user PATH and current session PATH
$currentUserPath = [Environment]::GetEnvironmentVariable("Path", "User")
$pathParts = @()
if ($currentUserPath) {
    $pathParts = $currentUserPath.Split(";") | Where-Object { $_ -ne "" }
}
if ($pathParts -notcontains $VenvScripts) {
    $newUserPath = ($pathParts + $VenvScripts) -join ";"
    [Environment]::SetEnvironmentVariable("Path", $newUserPath, "User")
}
if (($env:PATH.Split(";")) -notcontains $VenvScripts) {
    $env:PATH = "$VenvScripts;$env:PATH"
}

Write-Host "  [4/4] Added $VenvScripts to PATH." -ForegroundColor Green
Write-Host ""
Write-Host "  SUCCESS! Neuro Audio CLI is ready to use." -ForegroundColor Green
Write-Host ""
Write-Host "  Quick start (works right now in PowerShell):" -ForegroundColor White
Write-Host "    neuro-audio                       # Open interactive menu" -ForegroundColor Cyan
Write-Host "    neuro `"<url>`" -f mp3 -q 320       # Extract MP3 at 320 kbps" -ForegroundColor Cyan
Write-Host "    neuro `"video.mp4`" -f flac         # Convert local video to FLAC" -ForegroundColor Cyan
Write-Host "    neuro analyze `"<url>`"             # Inspect metadata & streams" -ForegroundColor Cyan
Write-Host "    neuro formats                     # List all formats & presets" -ForegroundColor Cyan
Write-Host "    neuro doctor                      # Check FFmpeg / yt-dlp / Node" -ForegroundColor Cyan
Write-Host ""

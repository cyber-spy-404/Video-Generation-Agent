<#
.SYNOPSIS
  Headless Web-App Setup & Supervisor for VoiceStudio (https://github.com/debpalash/VoiceStudio.git)
  Runs VoiceStudio's Python 3.11 FastAPI + React Web UI directly at http://127.0.0.1:3900
  without Electron desktop app mode, with all runtime/engines/models on D:\VoiceStudio\.
#>
param(
  [switch]$Launch,
  [switch]$Stop,
  [switch]$BootstrapRuntime,
  [switch]$Docker
)

$ErrorActionPreference = 'Stop'
$baseDir = Split-Path -Parent $PSScriptRoot
$vsRoot = 'D:\VoiceStudio'
$resDir = "$env:LOCALAPPDATA\Programs\VoiceStudio\resources"
$uvExe = Join-Path $resDir 'tools\uv.exe'
$pyExe = "$vsRoot\venv\Scripts\python.exe"
$mainPy = Join-Path $resDir 'backend\main.py'

foreach ($dir in @("$vsRoot\data", "$vsRoot\engines", "$vsRoot\models", "$vsRoot\venv", "$vsRoot\uv-cache", "$vsRoot\python")) {
  New-Item -ItemType Directory -Path $dir -Force | Out-Null
}
[Environment]::SetEnvironmentVariable('OMNIVOICE_ENGINES_DIR', "$vsRoot\engines", 'User')
[Environment]::SetEnvironmentVariable('OMNIVOICE_DATA_DIR', "$vsRoot\data", 'User')
[Environment]::SetEnvironmentVariable('OMNIVOICE_CACHE_DIR', "$vsRoot\models", 'User')
[Environment]::SetEnvironmentVariable('OMNIVOICE_ANALYTICS_DISABLED', '1', 'User')
$env:OMNIVOICE_ENGINES_DIR = "$vsRoot\engines"
$env:OMNIVOICE_DATA_DIR = "$vsRoot\data"
$env:OMNIVOICE_CACHE_DIR = "$vsRoot\models"
$env:OMNIVOICE_ANALYTICS_DISABLED = '1'

if ($Stop) {
  Write-Host '[*] Stopping headless VoiceStudio Python Web Service...'
  Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match 'VoiceStudio\\resources\\backend\\main\.py' } | ForEach-Object {
    Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
  }
  exit 0
}

if ($Docker) {
  Write-Host '[*] Starting VoiceStudio headless CPU Docker container on http://127.0.0.1:3900...'
  docker run -d --name omnivoice `
    -p 127.0.0.1:3900:3900 `
    -e OMNIVOICE_DATA_DIR=/app/omnivoice_data `
    -e OMNIVOICE_ANALYTICS_DISABLED=1 `
    -v D:/VoiceStudio/data:/app/omnivoice_data `
    ghcr.io/debpalash/voicestudio:stable
  exit $LASTEXITCODE
}

if ($BootstrapRuntime -or -not (Test-Path $pyExe)) {
  if (-not (Test-Path $uvExe)) {
    throw "VoiceStudio resources not found at $resDir. Install VoiceStudio first."
  }
  Write-Host '[*] Bootstrapping isolated VoiceStudio Python 3.11 CPU environment into D:\VoiceStudio\venv...'
  $env:UV_PROJECT_ENVIRONMENT = "$vsRoot\venv"
  $env:UV_CACHE_DIR = "$vsRoot\uv-cache"
  $env:UV_PYTHON_INSTALL_DIR = "$vsRoot\python"
  $env:UV_LINK_MODE = 'copy'
  $env:UV_CONCURRENT_DOWNLOADS = '3'
  $env:UV_HTTP_TIMEOUT = '600'
  Push-Location $resDir
  try {
    & $uvExe sync --frozen --no-dev --no-group cuda --group cpu --python 3.11
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
  } finally {
    Pop-Location
  }
}

if (-not (Test-Path $pyExe)) {
  throw "VoiceStudio Python runtime missing at $pyExe"
}

if ($Launch) {
  Write-Host '[*] Starting headless VoiceStudio Python Web Service (no Electron UI) at http://127.0.0.1:3900...'
  python -c "import os,sys; sys.path.insert(0, r'$baseDir'); from modules.voicestudio_client import voicestudio_server; print(voicestudio_server.start_server(wait_ready=True, timeout=90))"
}

Write-Host '[*] Checking VoiceStudio backend health (http://127.0.0.1:3900/health)...'
try {
  $resp = Invoke-RestMethod -Uri 'http://127.0.0.1:3900/health' -TimeoutSec 2
  Write-Host "[+] VoiceStudio Web Service ONLINE (Web UI + API at http://127.0.0.1:3900): $($resp | ConvertTo-Json -Compress)"
} catch {
  Write-Host '[*] VoiceStudio Web Service is stopped (run with -Launch, or launch: python run.py).'
}

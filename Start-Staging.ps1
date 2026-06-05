# CI Scientists - STAGING launcher (run from the staging worktree).
#
# Brings up an isolated copy of the full backend in Docker under the Compose
# project `pharmaci_staging`, on offset host ports, LOCAL-ONLY (no tunnel).
# It is physically separate from production: different containers, network,
# and volumes, so it cannot touch prod data.
#
# Run from the staging worktree root:
#   powershell -ExecutionPolicy Bypass -File .\Start-Staging.ps1
#
# App:           http://localhost:8001
# Flower:        http://localhost:5556
# MinIO console: http://localhost:9011
# FreshRSS:      http://localhost:8082
# See DOCS/ENVIRONMENTS.md for the full walkthrough.

$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
Set-Location $root

function Section($msg) { Write-Host "`n=== $msg ===" -ForegroundColor Cyan }

# -- 1. Prerequisites ---------------------------------------------------------
Section "Checking prerequisites"
foreach ($cmd in 'docker', 'node', 'npm') {
  if (-not (Get-Command $cmd -ErrorAction SilentlyContinue)) {
    Write-Host "  '$cmd' not found. Install it first." -ForegroundColor Red
    exit 1
  }
}

# -- 2. Staging env (pharma_ci/.env) ------------------------------------------
Section "Checking staging configuration"
$envPath = Join-Path $root 'pharma_ci\.env'
$examplePath = Join-Path $root 'pharma_ci\.env.staging.example'
if (-not (Test-Path $envPath)) {
  if (Test-Path $examplePath) {
    Copy-Item $examplePath $envPath
    Write-Host "  Created pharma_ci/.env from .env.staging.example." -ForegroundColor Yellow
    Write-Host "  >> Edit it to add your OpenAI key, then re-run." -ForegroundColor Yellow
    exit 1
  } else {
    Write-Host "  Missing pharma_ci/.env (and template). Aborting." -ForegroundColor Red
    exit 1
  }
}

$envText = Get-Content $envPath -Raw

# SAFETY GUARD: this script must only ever run against the staging project.
# If pharma_ci/.env is not the staging one, refuse (prevents touching prod).
if ($envText -notmatch '(?m)^COMPOSE_PROJECT_NAME=pharmaci_staging\s*$') {
  Write-Host "  REFUSING TO RUN: pharma_ci/.env does not set" -ForegroundColor Red
  Write-Host "  COMPOSE_PROJECT_NAME=pharmaci_staging." -ForegroundColor Red
  Write-Host "  This looks like a production or misconfigured checkout - aborting" -ForegroundColor Red
  Write-Host "  so production is never affected." -ForegroundColor Red
  exit 1
}

# Ensure a strong AUTH_SECRET_KEY exists (the API refuses to start without one).
if ($envText -notmatch '(?m)^AUTH_SECRET_KEY=\S' -or $envText -match '(?m)^AUTH_SECRET_KEY=replace-with') {
  $bytes = New-Object byte[] 48
  [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
  $secret = ([Convert]::ToBase64String($bytes)) -replace '[+/=]', ''
  if ($envText -match '(?m)^AUTH_SECRET_KEY=.*$') {
    $envText = [regex]::Replace($envText, '(?m)^AUTH_SECRET_KEY=.*$', "AUTH_SECRET_KEY=$secret")
  } else {
    $envText += "`r`nAUTH_SECRET_KEY=$secret`r`n"
  }
  Set-Content -Path $envPath -Value $envText -Encoding utf8
  Write-Host "  Generated a random staging AUTH_SECRET_KEY." -ForegroundColor Green
}

# Read the staging API port from .env (default 8001) for the health probe + URLs.
$apiPort = 8001
if ($envText -match '(?m)^API_PORT=(\d+)') { $apiPort = [int]$Matches[1] }

# -- 3. Build the web app (served by the backend at STATIC_DIR=/app/web) -------
Section "Building the web app"
if (-not (Test-Path (Join-Path $root 'node_modules'))) { npm install }
npm run build
Write-Host "  Built to .\dist (mounted into the staging API container as /app/web)." -ForegroundColor Green

# -- 4. Start the staging backend stack ---------------------------------------
Section "Starting the staging backend (Docker, project pharmaci_staging)"
Push-Location (Join-Path $root 'pharma_ci')
try {
  docker compose up -d --build
} finally {
  Pop-Location
}

Write-Host "  Waiting for the staging API to become healthy..." -NoNewline
$ok = $false
for ($i = 0; $i -lt 60; $i++) {
  try {
    $r = Invoke-WebRequest -Uri "http://localhost:$apiPort/health" -UseBasicParsing -TimeoutSec 3
    if ($r.StatusCode -eq 200) { $ok = $true; break }
  } catch { Start-Sleep -Seconds 3; Write-Host '.' -NoNewline }
}
if ($ok) { Write-Host " online." -ForegroundColor Green }
else { Write-Host " not responding yet - check 'docker compose logs api'." -ForegroundColor Yellow }

Section "Done (STAGING - local only, no tunnel)"
Write-Host "App:           http://localhost:$apiPort"
Write-Host "Flower:        http://localhost:5556"
Write-Host "MinIO console: http://localhost:9011  (user/pass: minioadmin)"
Write-Host "FreshRSS:      http://localhost:8082  (first run: complete the wizard, see DOCS/ENVIRONMENTS.md)"
Write-Host ""
Write-Host "Stop staging when idle:  cd pharma_ci ; docker compose down" -ForegroundColor DarkGray
Write-Host "Production is untouched and still running on its own ports (8000)." -ForegroundColor DarkGray

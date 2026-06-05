# CI Scientists — Team Server launcher (run on YOUR PC, the one that stays on).
#
# Brings up the full backend in Docker, builds the web app, and exposes it to
# your team over your private Tailscale network. Team members just install
# Tailscale, sign in, and open the printed https://<your-pc>.ts.net URL.
#
# Run from the project root:  powershell -ExecutionPolicy Bypass -File .\Start-Team-Server.ps1
# See DOCS/TEAM_ACCESS.md for the full walkthrough.

$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
Set-Location $root

function Section($msg) { Write-Host "`n=== $msg ===" -ForegroundColor Cyan }

# ── 1. Prerequisites ─────────────────────────────────────────────────────────
Section "Checking prerequisites"
foreach ($cmd in 'docker', 'node', 'npm') {
  if (-not (Get-Command $cmd -ErrorAction SilentlyContinue)) {
    Write-Host "  '$cmd' not found. Install it first (see DOCS/TEAM_ACCESS.md)." -ForegroundColor Red
    exit 1
  }
}
$hasTailscale = [bool](Get-Command tailscale -ErrorAction SilentlyContinue)
if (-not $hasTailscale) {
  Write-Host "  Tailscale not found — the stack will still run locally, but the team" -ForegroundColor Yellow
  Write-Host "  can't reach it until you install Tailscale (https://tailscale.com/download)." -ForegroundColor Yellow
}

# ── 2. Backend env (pharma_ci/.env) ──────────────────────────────────────────
Section "Checking backend configuration"
$envPath = Join-Path $root 'pharma_ci\.env'
$examplePath = Join-Path $root 'pharma_ci\.env.example'
if (-not (Test-Path $envPath)) {
  Copy-Item $examplePath $envPath
  Write-Host "  Created pharma_ci/.env from the template." -ForegroundColor Yellow
}

$envText = Get-Content $envPath -Raw

# Ensure a strong AUTH_SECRET_KEY exists (the API refuses to start without one).
if ($envText -notmatch '(?m)^AUTH_SECRET_KEY=\S') {
  $bytes = New-Object byte[] 48
  [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
  $secret = ([Convert]::ToBase64String($bytes)) -replace '[+/=]', ''
  if ($envText -match '(?m)^AUTH_SECRET_KEY=.*$') {
    $envText = [regex]::Replace($envText, '(?m)^AUTH_SECRET_KEY=.*$', "AUTH_SECRET_KEY=$secret")
  } else {
    $envText += "`r`nAUTH_SECRET_KEY=$secret`r`n"
  }
  Set-Content -Path $envPath -Value $envText -Encoding utf8
  Write-Host "  Generated a random AUTH_SECRET_KEY." -ForegroundColor Green
}

if ($envText -match '(?m)^ADMIN_EMAIL=you@example\.com' -or $envText -notmatch '(?m)^ADMIN_EMAIL=\S') {
  Write-Host "  ⚠ Set ADMIN_EMAIL and ADMIN_PASSWORD in pharma_ci/.env, then re-run." -ForegroundColor Yellow
  Write-Host "    They become your first admin login (the init step seeds it)." -ForegroundColor Yellow
}

# ── 3. Build the web app (served by the backend at STATIC_DIR=/app/web) ───────
Section "Building the web app"
if (-not (Test-Path (Join-Path $root 'node_modules'))) { npm install }
npm run build
Write-Host "  Built to .\dist (mounted into the API container as /app/web)." -ForegroundColor Green

# ── 4. Start the backend stack (always-on; restart: unless-stopped) ──────────
Section "Starting the backend (Docker)"
Push-Location (Join-Path $root 'pharma_ci')
try {
  docker compose up -d --build
} finally {
  Pop-Location
}

Write-Host "  Waiting for the API to become healthy..." -NoNewline
$ok = $false
for ($i = 0; $i -lt 60; $i++) {
  try {
    $r = Invoke-WebRequest -Uri 'http://localhost:8000/health' -UseBasicParsing -TimeoutSec 3
    if ($r.StatusCode -eq 200) { $ok = $true; break }
  } catch { Start-Sleep -Seconds 3; Write-Host '.' -NoNewline }
}
if ($ok) { Write-Host " online." -ForegroundColor Green }
else { Write-Host " not responding yet — check 'docker compose logs api'." -ForegroundColor Yellow }

# ── 5. Expose to the team over Tailscale ─────────────────────────────────────
if ($hasTailscale) {
  Section "Publishing over Tailscale"
  try {
    # Proxy https://<this-machine>.<tailnet>.ts.net  →  http://localhost:8000
    tailscale serve --bg 8000 | Out-Null
    Write-Host "  Tailscale serve is running. Your team URL:" -ForegroundColor Green
    tailscale serve status
  } catch {
    Write-Host "  Could not configure 'tailscale serve'. Are you signed in (tailscale up)?" -ForegroundColor Yellow
    Write-Host "  Then run:  tailscale serve --bg 8000" -ForegroundColor Yellow
  }
}

Section "Done"
Write-Host "Locally:  http://localhost:8000"
Write-Host "Team:     the https://<your-pc>.ts.net URL shown above (they must be on your tailnet)."
Write-Host "Manage accounts: sign in as admin, open the avatar menu -> 'Team & Access'."

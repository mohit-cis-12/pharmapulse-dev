# CI Scientists — Public Server launcher (run on YOUR PC, the one that stays on).
#
# Brings up the full backend in Docker, builds the web app, and exposes it to
# the public internet over a free Cloudflare Tunnel. Anyone you give the URL to
# can open it in any browser — no install, no Tailscale, no port-forwarding.
#
# The backend ALSO serves the web app (one URL, no separate frontend deploy and
# no CORS), so the tunnel only has to point at http://localhost:8000.
#
# Two modes (auto-detected):
#   • Quick tunnel  (default, $0, no domain) → a random https://<x>.trycloudflare.com
#                    URL that changes each restart. Great for sharing now.
#   • Named tunnel  (stable URL) → set CLOUDFLARE_TUNNEL_TOKEN in pharma_ci/.env.
#                    Needs a free Cloudflare account + a domain. See DOCS/PUBLIC_ACCESS.md.
#
# Run from the project root:  powershell -ExecutionPolicy Bypass -File .\Start-Public-Server.ps1
# Full walkthrough: DOCS/PUBLIC_ACCESS.md

$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
Set-Location $root

function Section($msg) { Write-Host "`n=== $msg ===" -ForegroundColor Cyan }

# ── 1. Prerequisites ─────────────────────────────────────────────────────────
Section "Checking prerequisites"
foreach ($cmd in 'docker', 'node', 'npm') {
  if (-not (Get-Command $cmd -ErrorAction SilentlyContinue)) {
    Write-Host "  '$cmd' not found. Install it first (see DOCS/PUBLIC_ACCESS.md)." -ForegroundColor Red
    exit 1
  }
}
$cf = Get-Command cloudflared -ErrorAction SilentlyContinue
if (-not $cf) {
  Write-Host "  cloudflared not found — installing via winget..." -ForegroundColor Yellow
  try {
    winget install --id Cloudflare.cloudflared -e --accept-package-agreements --accept-source-agreements
  } catch {
    Write-Host "  winget install failed. Download cloudflared manually:" -ForegroundColor Red
    Write-Host "    https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/downloads/" -ForegroundColor Red
    exit 1
  }
  # winget may not refresh PATH in this session — re-resolve, then fall back to
  # the known install locations (the MSI lands in Program Files (x86)).
  $cf = Get-Command cloudflared -ErrorAction SilentlyContinue
  if (-not $cf) {
    $progX86 = [Environment]::GetEnvironmentVariable('ProgramFiles(x86)')
    $candidates = @()
    if ($progX86) { $candidates += (Join-Path $progX86 'cloudflared\cloudflared.exe') }
    $candidates += (Join-Path $env:ProgramFiles 'cloudflared\cloudflared.exe')
    foreach ($guess in $candidates) {
      if (Test-Path $guess) { $cf = [pscustomobject]@{ Source = $guess }; break }
    }
  }
  if (-not $cf) {
    Write-Host "  cloudflared installed but not on PATH yet. Close and reopen PowerShell, then re-run." -ForegroundColor Yellow
    exit 1
  }
}
Write-Host "  cloudflared: $($cf.Source)" -ForegroundColor Green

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

# ── 5. Expose to the world over Cloudflare Tunnel ─────────────────────────────
Section "Publishing over Cloudflare Tunnel"

# Stop any tunnel this script started earlier so we don't stack duplicates.
Get-Process cloudflared -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue

$token = $null
if ($envText -match '(?m)^CLOUDFLARE_TUNNEL_TOKEN=([^\r\n#]+)') {
  $token = $Matches[1].Trim().Trim('"').Trim("'")
}

if ($token) {
  Write-Host "  Named-tunnel token found — starting your stable hostname." -ForegroundColor Green
  Start-Process -FilePath $cf.Source -ArgumentList @('tunnel', 'run', '--token', $token) -WindowStyle Hidden
  Write-Host "  Tunnel running. Your public URL is the hostname you mapped in the" -ForegroundColor Green
  Write-Host "  Cloudflare Zero Trust dashboard (Networks → Tunnels → your tunnel)." -ForegroundColor Green
  Write-Host ""
  Write-Host "  For TRUE 24/7 (survives reboot), install it once as a Windows service" -ForegroundColor Yellow
  Write-Host "  from an ADMIN PowerShell:" -ForegroundColor Yellow
  Write-Host "    cloudflared service install $token" -ForegroundColor Yellow
}
else {
  Write-Host "  No named tunnel configured — starting a FREE quick tunnel." -ForegroundColor Yellow
  $outLog = Join-Path $root 'cloudflared-quick.out.log'
  $errLog = Join-Path $root 'cloudflared-quick.err.log'
  foreach ($f in @($outLog, $errLog)) { if (Test-Path $f) { Remove-Item $f -Force } }

  Start-Process -FilePath $cf.Source `
    -ArgumentList @('tunnel', '--url', 'http://localhost:8000') `
    -WindowStyle Hidden -RedirectStandardOutput $outLog -RedirectStandardError $errLog

  Write-Host "  Waiting for the public URL..." -NoNewline
  $url = $null
  for ($i = 0; $i -lt 30; $i++) {
    Start-Sleep -Seconds 1; Write-Host '.' -NoNewline
    foreach ($f in @($errLog, $outLog)) {
      if (Test-Path $f) {
        $m = Select-String -Path $f -Pattern 'https://[a-z0-9-]+\.trycloudflare\.com' -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($m) { $url = $m.Matches[0].Value; break }
      }
    }
    if ($url) { break }
  }
  Write-Host ""
  if ($url) {
    Write-Host "  PUBLIC URL:  $url" -ForegroundColor Green
    Write-Host "  Share that link — it opens in any browser, anywhere, no install needed." -ForegroundColor Green
    Write-Host ""
    Write-Host "  NOTE: a quick-tunnel URL is EPHEMERAL — it changes every restart, and" -ForegroundColor Yellow
    Write-Host "  Cloudflare may rate-limit it. For a permanent, production URL set up a" -ForegroundColor Yellow
    Write-Host "  named tunnel (DOCS/PUBLIC_ACCESS.md → 'Permanent URL')." -ForegroundColor Yellow
  } else {
    Write-Host "  Could not read the URL automatically. Look for the https://...trycloudflare.com" -ForegroundColor Yellow
    Write-Host "  line in: $errLog" -ForegroundColor Yellow
  }
}

Section "Done"
Write-Host "Locally:   http://localhost:8000"
Write-Host "Public:    the Cloudflare URL shown above."
Write-Host "Accounts:  sign in as admin, open the avatar menu → 'Team & Access'."
Write-Host ""
Write-Host "Stop the public tunnel (backend keeps running):" -ForegroundColor DarkGray
Write-Host "  Get-Process cloudflared | Stop-Process" -ForegroundColor DarkGray

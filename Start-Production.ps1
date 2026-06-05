# CI Scientists - PRODUCTION launcher (SAFE / non-destructive).
#
# This is the everyday "make sure production is up" button. It will NOT disrupt
# the live service:
#   * NO image rebuild and NO container recreate - 'docker compose up -d' is a
#     no-op when the stack is already running (it only starts anything that is
#     down).
#   * It does NOT touch a running Cloudflare tunnel, so your public URL stays the
#     same (restarting a quick tunnel would hand the client a new link).
#   * It only builds the web app if dist/ is missing.
#
# For a deliberate full rebuild + fresh tunnel (a maintenance-window action),
# use Start-Public-Server.ps1 instead.
#
# Run:  powershell -ExecutionPolicy Bypass -File .\Start-Production.ps1

$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
Set-Location $root

function Section($m) { Write-Host "`n=== $m ===" -ForegroundColor Cyan }

# -- 1. Web build only if missing (do NOT rebuild a working prod needlessly) ---
if (-not (Test-Path (Join-Path $root 'dist\index.html'))) {
  Section "Building web app (dist/ is missing)"
  if (-not (Test-Path (Join-Path $root 'node_modules'))) { npm install }
  npm run build
} else {
  Write-Host "Web build present (dist/) - leaving it as-is." -ForegroundColor DarkGray
}

# -- 2. Ensure the stack is up - NO --build, NO --force-recreate ---------------
Section "Ensuring the backend is up (no rebuild, no recreate)"
Push-Location (Join-Path $root 'pharma_ci')
try { docker compose up -d } finally { Pop-Location }

# -- 3. Health check -----------------------------------------------------------
Write-Host "Waiting for the API on :8000..." -NoNewline
$ok = $false
for ($i = 0; $i -lt 40; $i++) {
  try {
    $r = Invoke-WebRequest 'http://localhost:8000/health' -UseBasicParsing -TimeoutSec 3
    if ($r.StatusCode -eq 200) { $ok = $true; break }
  } catch { Start-Sleep -Seconds 3; Write-Host '.' -NoNewline }
}
if ($ok) { Write-Host " healthy." -ForegroundColor Green }
else { Write-Host " not responding yet - check 'cd pharma_ci; docker compose logs api'." -ForegroundColor Yellow }

# -- 4. Public tunnel: confirm, but NEVER restart a running one ----------------
Section "Public tunnel"
$cf = Get-Process cloudflared -ErrorAction SilentlyContinue
if ($cf) {
  Write-Host "Cloudflare tunnel already running (PID $($cf.Id -join ', '))." -ForegroundColor Green
  Write-Host "Left untouched so the public URL stays stable." -ForegroundColor Green
} else {
  Write-Host "No Cloudflare tunnel is running - the public URL is currently DOWN." -ForegroundColor Yellow
  Write-Host "To start a tunnel (note: a quick tunnel creates a NEW public URL), run:" -ForegroundColor Yellow
  Write-Host "  powershell -ExecutionPolicy Bypass -File .\Start-Public-Server.ps1" -ForegroundColor Yellow
}

Section "Done (PRODUCTION - safe start)"
Write-Host "Local:   http://localhost:8000"
Write-Host "Public:  unchanged if the tunnel was already up."
Write-Host ""
Write-Host "Stop the backend? (rarely needed) cd pharma_ci ; docker compose stop   <- 'stop', never 'down -v'" -ForegroundColor DarkGray

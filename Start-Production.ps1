# CI Scientists - PRODUCTION launcher (one click = everything up).
#
# Click the desktop "CI Scientists - PRODUCTION" icon and this:
#   1. starts Docker Desktop if it isn't running (e.g. after a reboot),
#   2. ensures the backend stack is up  - NO rebuild, NO container recreate
#      ('docker compose up -d' is a no-op when it's already running),
#   3. health-checks the API on :8000,
#   4. ensures the Cloudflare tunnel is up and prints the public URL -
#      if a tunnel is already running it is LEFT ALONE so the URL doesn't change.
#
# It is safe to click anytime: it never rebuilds images, never recreates live
# containers, and never restarts a running tunnel.
# For a deliberate full rebuild (maintenance window) use Start-Public-Server.ps1.
#
# Run:  powershell -ExecutionPolicy Bypass -File .\Start-Production.ps1
#
# -Unattended is set by the "CI Scientists - Production autostart" scheduled task
# so it runs headless after a reboot (no interactive prompts).

param([switch]$Unattended)

$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
Set-Location $root

function Section($m) { Write-Host "`n=== $m ===" -ForegroundColor Cyan }

# -- 1. Make sure the Docker engine is running (off after a reboot) ------------
Section "Checking Docker"
docker info *> $null
if ($LASTEXITCODE -ne 0) {
  Write-Host "Docker engine not responding - starting Docker Desktop..." -ForegroundColor Yellow
  $dd = Join-Path $env:ProgramFiles 'Docker\Docker\Docker Desktop.exe'
  if (Test-Path $dd) { Start-Process $dd } else { Write-Host "  Could not find Docker Desktop.exe - start Docker manually." -ForegroundColor Red }
  Write-Host "  Waiting for Docker to be ready..." -NoNewline
  for ($i = 0; $i -lt 90; $i++) {
    Start-Sleep -Seconds 3; Write-Host '.' -NoNewline
    docker info *> $null; if ($LASTEXITCODE -eq 0) { break }
  }
  Write-Host ""
}
if ($LASTEXITCODE -eq 0) { Write-Host "Docker is running." -ForegroundColor Green }
else { Write-Host "Docker still not ready - open Docker Desktop, then re-run." -ForegroundColor Red; if (-not $Unattended) { Read-Host "Press Enter to exit" }; exit 1 }

# -- 2. Web build only if missing (don't rebuild a working prod needlessly) ----
if (-not (Test-Path (Join-Path $root 'dist\index.html'))) {
  Section "Building web app (dist/ is missing)"
  if (-not (Test-Path (Join-Path $root 'node_modules'))) { npm install }
  npm run build
}

# -- 3. Ensure the stack is up - NO --build, NO --force-recreate ---------------
Section "Ensuring the backend is up (no rebuild, no recreate)"
Push-Location (Join-Path $root 'pharma_ci')
try { docker compose up -d } finally { Pop-Location }

# -- 4. Health check -----------------------------------------------------------
Write-Host "Waiting for the API on :8000..." -NoNewline
$ok = $false
for ($i = 0; $i -lt 40; $i++) {
  try {
    $r = Invoke-WebRequest 'http://127.0.0.1:8000/health' -UseBasicParsing -TimeoutSec 3
    if ($r.StatusCode -eq 200) { $ok = $true; break }
  } catch { Start-Sleep -Seconds 3; Write-Host '.' -NoNewline }
}
if ($ok) { Write-Host " healthy." -ForegroundColor Green }
else { Write-Host " not responding yet - check 'cd pharma_ci; docker compose logs api'." -ForegroundColor Yellow }

# -- 5. Public tunnel: start it if down; NEVER restart a running one -----------
Section "Public tunnel"
$errLog = Join-Path $root 'cloudflared-quick.err.log'
$outLog = Join-Path $root 'cloudflared-quick.out.log'
$publicUrl = $null
$cf = Get-Process cloudflared -ErrorAction SilentlyContinue
if ($cf) {
  Write-Host "Cloudflare tunnel already running (PID $($cf.Id -join ', ')) - left as-is so the URL stays the same." -ForegroundColor Green
  if (Test-Path $errLog) {
    $m = Select-String -Path $errLog -Pattern 'https://[a-z0-9-]+\.trycloudflare\.com' -ErrorAction SilentlyContinue | Select-Object -Last 1
    if ($m) { $publicUrl = $m.Matches[0].Value }
  }
} else {
  $cfCmd = Get-Command cloudflared -ErrorAction SilentlyContinue
  if (-not $cfCmd) {
    Write-Host "cloudflared not found on PATH - cannot start the tunnel." -ForegroundColor Red
  } else {
    Write-Host "No tunnel running - starting a fresh quick tunnel..." -ForegroundColor Yellow
    foreach ($f in @($outLog, $errLog)) { if (Test-Path $f) { Remove-Item $f -Force } }
    Start-Process -FilePath $cfCmd.Source `
      -ArgumentList @('tunnel', '--url', 'http://localhost:8000') `
      -WindowStyle Hidden -RedirectStandardOutput $outLog -RedirectStandardError $errLog
    Write-Host "  Waiting for the public URL..." -NoNewline
    for ($i = 0; $i -lt 30; $i++) {
      Start-Sleep -Seconds 1; Write-Host '.' -NoNewline
      foreach ($f in @($errLog, $outLog)) {
        if (Test-Path $f) {
          $m = Select-String -Path $f -Pattern 'https://[a-z0-9-]+\.trycloudflare\.com' -ErrorAction SilentlyContinue | Select-Object -First 1
          if ($m) { $publicUrl = $m.Matches[0].Value; break }
        }
      }
      if ($publicUrl) { break }
    }
    Write-Host ""
    if ($publicUrl) { Write-Host "  Started. (Quick tunnel - this is a NEW URL; it changes each restart.)" -ForegroundColor Yellow }
    else { Write-Host "  Tunnel starting; URL not captured yet - check $errLog" -ForegroundColor Yellow }
  }
}

# -- Done ----------------------------------------------------------------------
Section "Done - PRODUCTION is up"
Write-Host "Local:   http://localhost:8000"
if ($publicUrl) { Write-Host "Public:  $publicUrl" -ForegroundColor Green }
else { Write-Host "Public:  (tunnel URL not detected - see cloudflared-quick.err.log)" -ForegroundColor Yellow }
Write-Host ""
Write-Host "You can close this window - the backend and tunnel keep running in the background." -ForegroundColor DarkGray

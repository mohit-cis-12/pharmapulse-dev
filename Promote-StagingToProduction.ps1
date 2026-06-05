# Promote-StagingToProduction.ps1
# ONE step to ship what you tested on STAGING to PRODUCTION - safely.
#
#   1. Saves (commits) any uncommitted work in the staging folder.
#   2. Takes a fresh PRODUCTION database backup (safety net, kept next to the repo).
#   3. Merges the 'staging' branch into 'main'.
#   4. Rebuilds production (frontend + backend) with the new code.
#   5. Health-checks, auto-retrying once or twice if Docker has a transient hiccup.
#   6. Leaves the public Cloudflare tunnel running (URL unchanged).
#
# A brief API blip is normal while production rebuilds - that is expected during
# a deploy. If anything goes wrong it tells you exactly how to roll back, and the
# DB backup means nothing is ever lost.
#
# Run from the PRODUCTION folder, or via the desktop "PROMOTE staging to production" icon.

$ErrorActionPreference = 'Stop'
$prod    = $PSScriptRoot
$parent  = Split-Path $prod -Parent
$staging = Join-Path $parent 'pharmapulse-ci-staging'

function Section($m) { Write-Host "`n=== $m ===" -ForegroundColor Cyan }
function Quit($code) { Read-Host "`nPress Enter to close"; exit $code }

Write-Host ""
Write-Host "  ============================================================  " -BackgroundColor DarkMagenta
Write-Host "    PROMOTE  STAGING  ->  PRODUCTION                            " -ForegroundColor White -BackgroundColor DarkMagenta
Write-Host "  ============================================================  " -BackgroundColor DarkMagenta

if (-not (Test-Path (Join-Path $staging 'pharma_ci'))) {
  Write-Host "`nStaging folder not found at $staging - aborting." -ForegroundColor Red; Quit 1
}

# -- 1. Save staging work ------------------------------------------------------
Section "1/5  Saving your staging work"
Push-Location $staging
try {
  if (git status --porcelain) {
    Write-Host "Uncommitted changes in staging:" -ForegroundColor Yellow
    git status --short
    $msg = Read-Host "`nShort note describing what you changed (blank = abort)"
    if ([string]::IsNullOrWhiteSpace($msg)) { Write-Host "Aborted - nothing changed." -ForegroundColor Yellow; Pop-Location; Quit 0 }
    git add -A
    git commit -m $msg | Out-Null
    Write-Host "Saved your changes on the staging branch." -ForegroundColor Green
  } else {
    Write-Host "Staging is already clean (everything committed)." -ForegroundColor Green
  }
  $stagingHead = (git rev-parse --short HEAD)
  $ahead = [int](git rev-list --count main..staging)
} finally { Pop-Location }

if ($ahead -eq 0) {
  Write-Host "`nStaging has nothing new that production doesn't already have. Nothing to promote." -ForegroundColor Yellow
  Quit 0
}
Write-Host "`nStaging is $ahead commit(s) ahead of production (latest: $stagingHead)."
$ans = Read-Host "Rebuild PRODUCTION with these changes? (a DB backup is taken first)  Type 'yes' to proceed"
if ($ans -ne 'yes') { Write-Host "Cancelled - production untouched." -ForegroundColor Yellow; Quit 0 }

# -- 2. Backup production DB ----------------------------------------------------
Section "2/5  Backing up the production database"
$ts = Get-Date -Format "yyyy-MM-dd_HHmmss"
$backup = Join-Path $parent "prod-backup-$ts.dump"
try {
  docker exec pharma_ci-postgres-1 sh -c "pg_dump -U postgres -Fc pharma_ci > /tmp/promote.dump"
  docker cp pharma_ci-postgres-1:/tmp/promote.dump $backup | Out-Null
  docker exec pharma_ci-postgres-1 rm -f /tmp/promote.dump
  Write-Host ("Backup saved: {0}  ({1} MB)" -f $backup, [math]::Round((Get-Item $backup).Length / 1MB, 1)) -ForegroundColor Green
} catch {
  Write-Host "Could not take a backup - aborting for safety." -ForegroundColor Red; Quit 1
}

# -- 3. Merge staging -> main ---------------------------------------------------
Section "3/5  Merging staging into production"
Push-Location $prod
try {
  $branch = (git rev-parse --abbrev-ref HEAD)
  if ($branch -ne 'main') { Write-Host "Production folder is on '$branch' (expected 'main') - aborting." -ForegroundColor Red; Pop-Location; Quit 1 }
  git merge staging --no-edit
  if ($LASTEXITCODE -ne 0) {
    Write-Host "`nMerge conflict - aborting safely. PRODUCTION was NOT changed." -ForegroundColor Red
    git merge --abort
    Write-Host "Ask for help resolving it, then re-run." -ForegroundColor Yellow
    Pop-Location; Quit 1
  }
  Write-Host "Merged staging into main." -ForegroundColor Green
} finally { Pop-Location }

# -- 4. Rebuild production (frontend + backend) --------------------------------
Section "4/5  Rebuilding production"
Push-Location $prod
try {
  if (-not (Test-Path (Join-Path $prod 'node_modules'))) { npm install }
  npm run build
} finally { Pop-Location }

$healthy = $false
Push-Location (Join-Path $prod 'pharma_ci')
try {
  docker compose build
  for ($attempt = 1; $attempt -le 3; $attempt++) {
    docker compose up -d
    Write-Host "Waiting for the API on :8000..." -NoNewline
    for ($i = 0; $i -lt 40; $i++) {
      try { $r = Invoke-WebRequest 'http://localhost:8000/health' -UseBasicParsing -TimeoutSec 3
            if ($r.StatusCode -eq 200) { $healthy = $true; break } } catch { Start-Sleep -Seconds 3; Write-Host '.' -NoNewline }
    }
    Write-Host ""
    if ($healthy) { break }
    Write-Host "Not healthy yet (attempt $attempt of 3) - reconciling and retrying..." -ForegroundColor Yellow
    Start-Sleep -Seconds 5
  }
} finally { Pop-Location }

# -- 5. Result -----------------------------------------------------------------
Section "5/5  Result"
if ($healthy) {
  Write-Host "PRODUCTION is live with your changes.  http://localhost:8000  (HTTP 200)" -ForegroundColor Green
  $cf = Get-Process cloudflared -ErrorAction SilentlyContinue
  if ($cf) { Write-Host "Public tunnel still running - the client URL is unchanged." -ForegroundColor Green }
  else { Write-Host "Note: no public tunnel running - click the PRODUCTION icon to bring it up." -ForegroundColor Yellow }
} else {
  Write-Host "Production did not come up healthy after 3 tries." -ForegroundColor Red
  Write-Host "Look at the logs:  cd pharma_ci ; docker compose logs init ; docker compose logs api" -ForegroundColor Yellow
  Write-Host "Roll back the code:  git -C `"$prod`" reset --hard HEAD~1   then double-click the PRODUCTION icon" -ForegroundColor Yellow
  Write-Host "Your DB backup is safe at:  $backup" -ForegroundColor Yellow
}
Quit 0

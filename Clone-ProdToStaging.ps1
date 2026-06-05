# CI Scientists - copy PRODUCTION data into STAGING (on demand).
#
# Use this only when you want to reproduce something against real data.
# It is READ-ONLY on production (a pg_dump snapshot) and writes ONLY to the
# staging database. The staging DB is overwritten with the prod copy.
#
#   powershell -ExecutionPolicy Bypass -File .\Clone-ProdToStaging.ps1
#   powershell -ExecutionPolicy Bypass -File .\Clone-ProdToStaging.ps1 -IncludeObjects   # also mirror MinIO files
#   ... -Force   # skip the confirmation prompt
#
# Both stacks must be running. See DOCS/ENVIRONMENTS.md.

param(
  [switch]$IncludeObjects,   # also mirror MinIO buckets (article HTML/PDFs/screenshots/alerts)
  [switch]$Force             # skip the confirmation prompt
)

$ErrorActionPreference = 'Stop'

function Get-Container([string]$project, [string]$service) {
  docker ps --filter "label=com.docker.compose.project=$project" `
            --filter "label=com.docker.compose.service=$service" `
            --format "{{.Names}}" | Select-Object -First 1
}

$PROD = 'pharma_ci'
$STG  = 'pharmaci_staging'

Write-Host "=== Clone production -> staging ===" -ForegroundColor Cyan

# -- Guards: both stacks must be up, and must be different containers ----------
$prodPg = Get-Container $PROD 'postgres'
$stgPg  = Get-Container $STG  'postgres'
if (-not $prodPg) { Write-Host "Production postgres not running (project '$PROD'). Aborting." -ForegroundColor Red; exit 1 }
if (-not $stgPg)  { Write-Host "Staging postgres not running (project '$STG'). Start staging first. Aborting." -ForegroundColor Red; exit 1 }
if ($prodPg -eq $stgPg) { Write-Host "Prod and staging resolved to the same container. Aborting for safety." -ForegroundColor Red; exit 1 }

Write-Host "  Production DB container: $prodPg  (read-only source)"
Write-Host "  Staging    DB container: $stgPg  (will be OVERWRITTEN)"

if (-not $Force) {
  $ans = Read-Host "This OVERWRITES the staging database with a copy of production. Type 'yes' to continue"
  if ($ans -ne 'yes') { Write-Host "Cancelled." -ForegroundColor Yellow; exit 0 }
}

$ts  = Get-Date -Format "yyyy-MM-dd_HHmmss"
$tmp = Join-Path $env:TEMP "prod-clone-$ts.dump"

# -- 1. Dump production (READ-ONLY on prod) -----------------------------------
Write-Host "`n[1/5] Dumping production database (read-only)..." -ForegroundColor Cyan
docker exec $prodPg sh -c "pg_dump -U postgres -Fc pharma_ci > /tmp/clone.dump"
docker cp "${prodPg}:/tmp/clone.dump" $tmp
docker exec $prodPg rm -f /tmp/clone.dump
Write-Host "  Dump size: $([math]::Round((Get-Item $tmp).Length/1MB,2)) MB"

# -- 2. Quiesce staging app containers (release DB connections) ---------------
Write-Host "[2/5] Stopping staging app containers..." -ForegroundColor Cyan
$stgApp = @('api','celery_worker','celery_beat','flower') | ForEach-Object { Get-Container $STG $_ } | Where-Object { $_ }
if ($stgApp) { docker stop $stgApp | Out-Null }

# -- 3. Drop & recreate the staging database ----------------------------------
Write-Host "[3/5] Recreating staging database..." -ForegroundColor Cyan
docker exec $stgPg psql -U postgres -d postgres -c `
  "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname='pharma_ci' AND pid <> pg_backend_pid();" | Out-Null
docker exec $stgPg psql -U postgres -d postgres -c "DROP DATABASE IF EXISTS pharma_ci;" | Out-Null
docker exec $stgPg psql -U postgres -d postgres -c "CREATE DATABASE pharma_ci;" | Out-Null

# -- 4. Restore into staging (TimescaleDB pre/post-restore dance) -------------
Write-Host "[4/5] Restoring into staging..." -ForegroundColor Cyan
docker cp $tmp "${stgPg}:/tmp/clone.dump"
docker exec $stgPg psql -U postgres -d pharma_ci -c "CREATE EXTENSION IF NOT EXISTS timescaledb;" | Out-Null
docker exec $stgPg psql -U postgres -d pharma_ci -c "SELECT timescaledb_pre_restore();" | Out-Null
# --no-owner: ignore prod role ownership; errors on the duplicate CREATE EXTENSION line are non-fatal.
docker exec $stgPg sh -c "pg_restore -U postgres -d pharma_ci --no-owner /tmp/clone.dump" 2>$null
docker exec $stgPg psql -U postgres -d pharma_ci -c "SELECT timescaledb_post_restore();" | Out-Null
docker exec $stgPg rm -f /tmp/clone.dump
Remove-Item $tmp -Force

# -- 5. Optional: mirror MinIO object buckets ---------------------------------
if ($IncludeObjects) {
  Write-Host "[5/5] Mirroring MinIO buckets (prod :9000 -> staging :9010)..." -ForegroundColor Cyan
  $mcScript = @'
mc alias set prod http://host.docker.internal:9000 minioadmin minioadmin &&
mc alias set stg  http://host.docker.internal:9010 minioadmin minioadmin &&
for b in pharma-ci-raw pharma-ci-pdfs pharma-ci-screenshots pharma-ci-alerts; do
  mc mb --ignore-existing "stg/$b";
  mc mirror --overwrite "prod/$b" "stg/$b";
done
'@
  docker run --rm --add-host host.docker.internal:host-gateway minio/mc sh -c $mcScript
} else {
  Write-Host "[5/5] Skipping object mirror (use -IncludeObjects to copy MinIO files)." -ForegroundColor DarkGray
}

# -- Restart staging app containers -------------------------------------------
Write-Host "Restarting staging app containers..." -ForegroundColor Cyan
$stgApp = @('celery_beat','celery_worker','api','flower') | ForEach-Object { Get-Container $STG $_ } | Where-Object { $_ }
if ($stgApp) { docker start $stgApp | Out-Null }

Write-Host "`nDone. Staging now contains a copy of PRODUCTION data as of $ts." -ForegroundColor Green
Write-Host "Production was not modified (read-only dump)." -ForegroundColor DarkGray

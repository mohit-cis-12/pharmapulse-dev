# Restore-Production.ps1
# Restore a backup (DB + optional MinIO objects) produced by Backup-Production.ps1.
# DESTRUCTIVE: it overwrites the TARGET stack's database (and object store).
#
# Default target is STAGING (so you can rehearse a restore safely). Restoring into
# PRODUCTION requires an extra, explicit confirmation.
#
#   # rehearse into staging (recommended first):
#   .\Restore-Production.ps1 -DumpFile "<OneDrive>\CI-Backups\db-XXXX.dump" `
#                            -MinioFile "<OneDrive>\CI-Backups\minio-XXXX.tgz"
#
#   # real disaster recovery into production:
#   .\Restore-Production.ps1 -DumpFile "...db-XXXX.dump" -Target production

param(
  [Parameter(Mandatory)][string]$DumpFile,
  [string]$MinioFile,
  [ValidateSet('staging','production')][string]$Target = 'staging',
  [switch]$Force
)

# 'Continue' so docker's stderr never aborts us mid-restore (we guard explicitly).
$ErrorActionPreference = 'Continue'
$proj = if ($Target -eq 'production') { 'pharma_ci' } else { 'pharmaci_staging' }
$minioVol = "${proj}_minio_data"

function Get-Container([string]$service) {
  docker ps --filter "label=com.docker.compose.project=$proj" `
            --filter "label=com.docker.compose.service=$service" `
            --format "{{.Names}}" | Select-Object -First 1
}

if (-not (Test-Path $DumpFile)) { Write-Host "Dump file not found: $DumpFile" -ForegroundColor Red; exit 1 }
$pg = Get-Container 'postgres'
if (-not $pg) { Write-Host "Target '$Target' (project $proj) postgres is not running. Start that stack first." -ForegroundColor Red; exit 1 }

Write-Host "Restore target : $Target  (project $proj, container $pg)" -ForegroundColor Cyan
Write-Host "DB dump        : $DumpFile"
if ($MinioFile) { Write-Host "MinIO archive  : $MinioFile" }

if (-not $Force) {
  if ($Target -eq 'production') {
    Write-Host "`n*** THIS OVERWRITES PRODUCTION DATA ***" -ForegroundColor Red
    if ((Read-Host "Type the word PRODUCTION to confirm") -ne 'PRODUCTION') { Write-Host "Cancelled." -ForegroundColor Yellow; exit 0 }
  }
  if ((Read-Host "Type 'yes' to proceed") -ne 'yes') { Write-Host "Cancelled." -ForegroundColor Yellow; exit 0 }
}

# -- Quiesce app containers ----------------------------------------------------
$app = @('api','celery_worker','celery_beat','flower') | ForEach-Object { Get-Container $_ } | Where-Object { $_ }
if ($app) { docker stop $app | Out-Null }

# -- Restore the database ------------------------------------------------------
Write-Host "Restoring database..." -ForegroundColor Cyan
docker cp $DumpFile "${pg}:/tmp/restore.dump" | Out-Null
docker exec $pg psql -U postgres -d postgres -c "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname='pharma_ci' AND pid <> pg_backend_pid();" | Out-Null
docker exec $pg psql -U postgres -d postgres -c "DROP DATABASE IF EXISTS pharma_ci;" | Out-Null
docker exec $pg psql -U postgres -d postgres -c "CREATE DATABASE pharma_ci;" | Out-Null
docker exec $pg psql -U postgres -d pharma_ci -c "CREATE EXTENSION IF NOT EXISTS timescaledb;" | Out-Null
docker exec $pg psql -U postgres -d pharma_ci -c "SELECT timescaledb_pre_restore();" | Out-Null
docker exec $pg sh -c "pg_restore -U postgres -d pharma_ci --no-owner /tmp/restore.dump" 2>$null
docker exec $pg psql -U postgres -d pharma_ci -c "SELECT timescaledb_post_restore();" | Out-Null
docker exec $pg rm -f /tmp/restore.dump
Write-Host "Database restored." -ForegroundColor Green

# -- Restore MinIO objects (optional) -----------------------------------------
if ($MinioFile -and (Test-Path $MinioFile)) {
  Write-Host "Restoring MinIO objects..." -ForegroundColor Cyan
  $minio = Get-Container 'minio'
  if ($minio) { docker stop $minio | Out-Null }
  $dir  = Split-Path $MinioFile -Parent
  $name = Split-Path $MinioFile -Leaf
  docker pull alpine *> $null
  docker run --rm -v "${minioVol}:/data" -v "${dir}:/backup:ro" alpine sh -c "rm -rf /data/* && tar xzf /backup/$name -C /data" *> $null
  if ($minio) { docker start $minio | Out-Null }
  Write-Host "MinIO restored." -ForegroundColor Green
}

# -- Restart app containers ----------------------------------------------------
$app2 = @('celery_beat','celery_worker','api','flower') | ForEach-Object { Get-Container $_ } | Where-Object { $_ }
if ($app2) { docker start $app2 | Out-Null }

Write-Host "`nRestore into '$Target' complete." -ForegroundColor Green
if ($Target -eq 'staging') { Write-Host "Check: http://localhost:8001/health" } else { Write-Host "Check: http://localhost:8000/health" }

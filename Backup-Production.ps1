# Backup-Production.ps1
# Off-site backup of PRODUCTION: the Postgres database AND the MinIO object store
# (raw HTML / PDFs / screenshots / generated alert .docx), copied into OneDrive so
# a copy lives off this machine. READ-ONLY on production.
#
#   powershell -ExecutionPolicy Bypass -File .\Backup-Production.ps1
#   ... -RetentionDays 30     # keep a month instead of the default 14
#   ... -BackupDir "D:\elsewhere"
#
# Runs daily via the "CI Scientists - Daily Backup" scheduled task (Setup-Backups.ps1).

param(
  [int]$RetentionDays = 14,
  [string]$BackupDir
)

# 'Continue' (not 'Stop'): docker writes progress to stderr, which PowerShell 5.1
# turns into terminating errors under 'Stop' when run head-less (Task Scheduler).
# We check success explicitly (Test-Path) instead.
$ErrorActionPreference = 'Continue'

function Get-Container([string]$service) {
  docker ps --filter "label=com.docker.compose.project=pharma_ci" `
            --filter "label=com.docker.compose.service=$service" `
            --format "{{.Names}}" | Select-Object -First 1
}

# -- Resolve the off-site (OneDrive) backup folder ----------------------------
if (-not $BackupDir) {
  $od = $env:OneDriveCommercial
  if (-not $od) { $od = $env:OneDrive }
  if (-not $od) { $od = Join-Path "C:\Users\$env:USERNAME" "OneDrive - ciscientists.com" }
  $BackupDir = Join-Path $od 'CI-Backups'
}
New-Item -ItemType Directory -Force -Path $BackupDir | Out-Null

$ts  = Get-Date -Format "yyyy-MM-dd_HHmmss"
$log = Join-Path $BackupDir 'backup.log'
function Log($m) { $line = "{0}  {1}" -f (Get-Date -Format "s"), $m; Add-Content -Path $log -Value $line; Write-Host $m }

Log "=== Backup start ($ts) -> $BackupDir ==="

# -- Guard: production must be up ---------------------------------------------
$pg = Get-Container 'postgres'
if (-not $pg) { Log "ERROR: production postgres container not running - skipping backup."; exit 1 }

# Stage in a local temp dir, then copy to OneDrive (avoids Docker-mounting OneDrive).
$tmp = Join-Path $env:TEMP "ci-backup-$ts"
New-Item -ItemType Directory -Force -Path $tmp | Out-Null

try {
  # -- 1. Database dump (custom format) ---------------------------------------
  $dbFile = "db-$ts.dump"
  docker exec $pg sh -c "pg_dump -U postgres -Fc pharma_ci > /tmp/db.dump"
  docker cp "${pg}:/tmp/db.dump" (Join-Path $tmp $dbFile) *> $null
  docker exec $pg rm -f /tmp/db.dump
  if (-not (Test-Path (Join-Path $tmp $dbFile))) { Log "ERROR: database dump was not produced - aborting."; exit 1 }
  $dbMB = [math]::Round((Get-Item (Join-Path $tmp $dbFile)).Length / 1MB, 1)
  Log "DB dump: $dbFile ($dbMB MB)"

  # -- 2. MinIO object store (tar the volume via a throwaway container) --------
  $minioVol = docker volume ls --format "{{.Name}}" | Select-String -Pattern '^pharma_ci_minio_data$' | Select-Object -First 1
  if ($minioVol) {
    $minioFile = "minio-$ts.tgz"
    docker pull alpine *> $null   # pre-pull so the run emits no stderr progress
    docker run --rm -v "pharma_ci_minio_data:/data:ro" -v "${tmp}:/backup" alpine sh -c "tar czf /backup/$minioFile -C /data ." *> $null
    if (Test-Path (Join-Path $tmp $minioFile)) {
      $mMB = [math]::Round((Get-Item (Join-Path $tmp $minioFile)).Length / 1MB, 1)
      Log "MinIO archive: $minioFile ($mMB MB)"
    } else { Log "WARN: MinIO archive was not produced." }
  } else { Log "WARN: pharma_ci_minio_data volume not found - skipping object backup." }

  # -- 3. Copy artifacts off-site (OneDrive) ----------------------------------
  Get-ChildItem $tmp -File | ForEach-Object { Copy-Item $_.FullName -Destination $BackupDir -Force }
  Log "Copied to off-site folder."
}
finally {
  Remove-Item $tmp -Recurse -Force -ErrorAction SilentlyContinue
}

# -- 4. Retention: drop backups older than N days -----------------------------
$cutoff = (Get-Date).AddDays(-$RetentionDays)
$old = Get-ChildItem $BackupDir -File | Where-Object { ($_.Name -like 'db-*.dump' -or $_.Name -like 'minio-*.tgz') -and $_.LastWriteTime -lt $cutoff }
foreach ($f in $old) { Remove-Item $f.FullName -Force; Log "Pruned old backup: $($f.Name)" }

Log "=== Backup done ==="

<#
.SYNOPSIS
  Publishes a SANITIZED snapshot of the platform into the shared OneDrive library.

.DESCRIPTION
  The live tree must NEVER live inside OneDrive: Docker bind-mounts it, and OneDrive
  Files On-Demand turns files into placeholders, which silently breaks the mounts.
  That is what took production down on 2026-07-13.

  So we do what Backup-Production.ps1 already does for backups: stage into a local
  temp dir, scrub secrets, and only then copy into OneDrive.

  This is ONE-WAY (live tree -> shared library). Nothing in the shared library is
  ever read back into the live tree.

.NOTES
  Secrets are excluded and the script HARD-FAILS if any slip through, because the
  destination is a SHARED library readable by everyone it is shared with.
#>
[CmdletBinding()]
param(
  [string] $Source = "C:\Dikshant\Platform\pharmapulse-ci v5",
  [string] $Dest   = "C:\Users\Admin\ciscientists.com\Vivek Singh - AI Initiatives 2026\pharmapulse-ci-publish",
  [switch] $WhatIf
)

$ErrorActionPreference = 'Stop'

# --- Guard: refuse to write anywhere that is not the dedicated publish folder -----
if ($Dest -notlike '*pharmapulse-ci-publish*') {
  throw "REFUSING TO RUN: destination '$Dest' is not a *pharmapulse-ci-publish* folder. This script mirrors (deletes!) and must never point at a live tree."
}
if (-not (Test-Path $Source)) { throw "Source not found: $Source" }

$stamp = Get-Date -Format 'yyyy-MM-dd_HHmmss'
$stage = Join-Path $env:TEMP "ppci-publish-$stamp"

# Directories that must never be published: build/dep noise, git internals, live state.
# meetily-main / MiroFish-main are vendored third-party source trees dumped in DOCS -
# not our code, hundreds of MB, and of no use to a reader of this repo.
$excludeDirs = @('node_modules', '.git', 'dist', 'test-results', 'tests_autoshots',
                 '.vscode', '.claude', 'live_media', '__pycache__', '.pytest_cache',
                 'meetily-main', 'MiroFish-main')

# The destination is a SHARED library, and a new hire is about to be given access.
# DOCS/ mixes technical documentation (publish it - it is the best onboarding material
# we have) with client CI work product in Office formats: Roche/Daiichi earnings
# write-ups, monitoring universes, trackers. Those are deliverables, not code, and must
# not be handed out with the codebase.
#
# This CANNOT be a plain extension filter. skills/*/templates/ci-alert-template.docx is
# a functional asset - the skills render alerts from it - and stripping it ships a
# broken repo. So the rule is scoped BY PATH: drop Office/archive files under DOCS\,
# but never touch anything in a templates\ directory, and never touch skills\ or
# TEMPLATES\ at all.
$docTypes = @('.docx', '.xlsx', '.pptx', '.pdf', '.zip', '.7z', '.rar')

# Files that must never be published: real credentials and live runtime state.
# NOTE: *.example templates ARE published on purpose - they document required keys.
$excludeFiles = @('.env', '.env.*', '!.env.example', 'Cloudflare.txt', '*.key', '*.pem',
                  '.tunnel-url', '.watchdog-state', '*.log', '*.err', '*.dump')

Write-Host "==> Staging sanitized snapshot to $stage" -ForegroundColor Cyan

$rcArgs = @($Source, $stage, '/E', '/COPY:DAT', '/DCOPY:DAT', '/R:1', '/W:1', '/MT:8', '/NFL', '/NDL', '/NP', '/NJH')
$rcArgs += '/XD'; $rcArgs += $excludeDirs
$rcArgs += '/XF'; $rcArgs += @('.env', '.env.local', '.env.prod', '.env.production',
                               'Cloudflare.txt', '.tunnel-url', '.watchdog-state',
                               '*.key', '*.pem', '*.log', '*.err', '*.dump')
robocopy @rcArgs | Out-Null
if ($LASTEXITCODE -ge 8) { throw "robocopy staging FAILED with exit code $LASTEXITCODE" }

# --- Scrub anything credential-bearing that robocopy's name filters missed --------
# Denylist by SHAPE, not by exact filename: .env.bak / .env.old / .env.save all exist
# in the wild and a name-by-name exclusion list will always lag reality.
# Everything matching .env* is dropped EXCEPT *.example, which we ship on purpose.
Get-ChildItem $stage -Recurse -File -Force -ErrorAction SilentlyContinue |
  Where-Object {
    ($_.Name -like '.env*' -and $_.Name -notlike '*.example') -or
    ($_.Name -match '(?i)(api[ _-]?key|secret|credential|password|token)\.txt$') -or
    ($_.Extension -in '.key', '.pem')
  } |
  ForEach-Object { Write-Host "    scrubbing secret: $($_.FullName.Replace($stage,''))" -ForegroundColor Yellow
                   Remove-Item $_.FullName -Force }

# --- Drop client work product: Office/archive files under DOCS\ only --------------
# Scoped by path, so functional assets like skills\*\templates\ci-alert-template.docx
# and anything under TEMPLATES\ survive. See the $docTypes note above.
$dropped = 0
Get-ChildItem (Join-Path $stage 'DOCS') -Recurse -File -Force -ErrorAction SilentlyContinue |
  Where-Object { $_.Extension -in $docTypes -and $_.FullName -notmatch '(?i)\\templates\\' } |
  ForEach-Object { Remove-Item $_.FullName -Force; $script:dropped++ }
Write-Host "    dropped $dropped client work-product file(s) from DOCS\ (kept all templates)" -ForegroundColor Yellow

# --- HARD GATE: refuse to publish if anything secret-shaped survived -------------
Write-Host "==> Secret gate" -ForegroundColor Cyan
$leaks = @()
$leaks += Get-ChildItem $stage -Recurse -File -Force -EA SilentlyContinue |
          Where-Object { $_.Name -eq '.env' -or ($_.Name -like '.env.*' -and $_.Name -notlike '*.example') }
$leaks += Get-ChildItem $stage -Recurse -File -Force -EA SilentlyContinue |
          Where-Object { $_.Name -match '(?i)(api[ _-]?key|credential)\.txt$' -or $_.Extension -in '.key','.pem' }
# Content scan for live key material.
$pattern = 'sk-ant-api[0-9]{2}-[A-Za-z0-9_-]{20,}|sk-[A-Za-z0-9]{40,}|AKIA[0-9A-Z]{16}|ghp_[A-Za-z0-9]{36}|-----BEGIN [A-Z ]*PRIVATE KEY-----'
$leaks += Get-ChildItem $stage -Recurse -File -Force -EA SilentlyContinue |
          Where-Object { $_.Length -lt 2MB -and $_.Extension -notin '.png','.jpg','.jpeg','.zip','.pdf','.docx','.xlsx' } |
          Where-Object { (Select-String -Path $_.FullName -Pattern $pattern -Quiet -EA SilentlyContinue) }

if ($leaks.Count -gt 0) {
  $leaks | Select-Object -Unique FullName | ForEach-Object { Write-Host "    LEAK: $($_.FullName)" -ForegroundColor Red }
  Remove-Item $stage -Recurse -Force -EA SilentlyContinue
  throw "ABORTED: secret-shaped content found in the staging snapshot. Nothing was published. The destination is a SHARED library - fix the leak first."
}
Write-Host "    clean - no secrets in snapshot" -ForegroundColor Green

$n = (Get-ChildItem $stage -Recurse -File -Force -EA SilentlyContinue).Count
Write-Host "==> Publishing $n files -> $Dest" -ForegroundColor Cyan

# /PURGE drops files we no longer ship, so the published copy does not accumulate
# stale code. It is safe here ONLY because $Dest is the dedicated publish folder,
# guarded above, and is written by nothing but this script.
#
# /XD .git is LOAD-BEARING: the publish folder is itself a git repo wired to
# github.com/dikshantbhatia09/pharmapulse-ci. We do not stage a .git, so without
# this exclusion /PURGE would delete the destination's .git and sever that remote.
$pubArgs = @($stage, $Dest, '/E', '/PURGE', '/XD', '.git', '/COPY:DAT', '/R:1', '/W:1', '/NFL', '/NDL', '/NP')

if ($WhatIf) {
  robocopy @pubArgs '/L' | Out-String -Width 120 | Write-Host
  Write-Host "(WhatIf: nothing was written)" -ForegroundColor Yellow
} else {
  robocopy @pubArgs '/MT:8' '/NJH' | Out-Null
  if ($LASTEXITCODE -ge 8) { throw "robocopy publish FAILED with exit code $LASTEXITCODE" }
  "Published $stamp from $Source ($n files)" |
    Out-File (Join-Path $Dest '_PUBLISHED.txt') -Encoding utf8
  Write-Host "==> Done. OneDrive will sync it to the shared library." -ForegroundColor Green
}

Remove-Item $stage -Recurse -Force -EA SilentlyContinue

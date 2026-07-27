# Which-Env.ps1 - prints a banner telling you what THIS folder is, and where the
# real environments actually live.
#
#   powershell -ExecutionPolicy Bypass -File .\Which-Env.ps1
#
# WHY THIS WAS REWRITTEN (2026-07-27)
#   The original was written when production ran on this laptop. It decided
#   "STAGING or PRODUCTION" and defaulted EVERYTHING ELSE to PRODUCTION - so a
#   worktree it didn't recognise (the `live` one) was announced in red as the live
#   client system for months. Production has since moved to the VPS. No folder on
#   this laptop is production any more, and the fail-safe default was backwards:
#   an unknown folder is a folder we know nothing about, not the most dangerous one.
#
#   Now: anything local is DEVELOPMENT, and the banner tells you where prod/staging
#   really are and how to reach them.

$root = $PSScriptRoot
$folder = Split-Path -Leaf $root

$branch = ''
try { $branch = (git -C $root branch --show-current 2>$null) } catch {}

$project = ''
$envFile = Join-Path $root 'pharma_ci\.env'
if (Test-Path $envFile) {
  foreach ($line in Get-Content $envFile) {
    if ($line -match '^\s*COMPOSE_PROJECT_NAME=(.+)$') { $project = $Matches[1].Trim() }
  }
}

$bar = ' ' * 62
Write-Host ""
Write-Host $bar -BackgroundColor DarkBlue
Write-Host ("   {0,-59}" -f "DEVELOPMENT  (this laptop)") -ForegroundColor White -BackgroundColor DarkBlue
Write-Host $bar -BackgroundColor DarkBlue
Write-Host ""
Write-Host ("  Folder  : {0}" -f $folder)
Write-Host ("  Branch  : {0}" -f $(if ($branch) { $branch } else { '(detached / unknown)' }))
if ($project) { Write-Host ("  Compose : {0}   <- leftover from when prod ran here" -f $project) -ForegroundColor DarkGray }
Write-Host ""
Write-Host "  Nothing in this folder can reach a client. Edit freely." -ForegroundColor Green
Write-Host ""

# The stack does not run on this laptop - say so plainly rather than let someone
# discover it through an hour of silent, exit-0 Docker failures.
Write-Host "  The Docker stack does NOT run here." -ForegroundColor Yellow
Write-Host "  api/celery cannot even be created (Windows bind-mount paths), compose" -ForegroundColor DarkGray
Write-Host "  hangs on healthchecks, and 'docker exec' returns exit 0 for anything -" -ForegroundColor DarkGray
Write-Host "  so a pg_dump here writes an EMPTY file and reports success." -ForegroundColor DarkGray
Write-Host ""
Write-Host "  Test logic locally:  cd pharma_ci; python tests/run_ci_suite.py"
Write-Host "  Test the web build:  cd pharma_ci/web; npm run lint; npm run build"
Write-Host ""

Write-Host "  The real environments are on the VPS (200.141.4.3):" -ForegroundColor Cyan
Write-Host "    STAGING     ssh ci-staging   -> http://localhost:8001  (auto-forwarded)"
Write-Host "                CI_ENV=staging /opt/ci/bin/deploy.sh --yes --gate"
Write-Host "    PRODUCTION  ssh ci-prod      -> https://app.ci-scientists.com"
Write-Host "                Dikshant only. See DOCS/SOP-BUILD-AND-SHIP.md before touching."
Write-Host ""
Write-Host "  Full runbook: DOCS/SOP-BUILD-AND-SHIP.md"
Write-Host ""

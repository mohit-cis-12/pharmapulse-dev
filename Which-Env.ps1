# Which-Env.ps1 - prints a big banner telling you whether THIS folder is
# PRODUCTION or STAGING, so you always know which environment you are about to
# build / start / act on.
#
#   powershell -ExecutionPolicy Bypass -File .\Which-Env.ps1
#
# Detection is based on the folder's own pharma_ci/.env (COMPOSE_PROJECT_NAME),
# the git branch, and the folder name - any one of them is enough.

$root = $PSScriptRoot
$envFile = Join-Path $root 'pharma_ci\.env'

$project = ''
if (Test-Path $envFile) {
  foreach ($line in Get-Content $envFile) {
    if ($line -match '^\s*COMPOSE_PROJECT_NAME=(.+)$') { $project = $Matches[1].Trim() }
  }
}
$branch = ''
try { $branch = (git -C $root branch --show-current 2>$null) } catch {}
$folder = Split-Path -Leaf $root

if ($project -eq 'pharmaci_staging' -or $branch -eq 'staging' -or $folder -like '*staging*') {
  $name = 'STAGING'; $port = 8001; $proj = 'pharmaci_staging'; $bg = 'DarkYellow'
} else {
  $name = 'PRODUCTION'; $port = 8000; $proj = 'pharma_ci'; $bg = 'DarkRed'
}

# Is the stack currently running? (docker compose ls lists only running projects)
$running = '(stopped)'
try {
  $lsText = docker compose ls 2>$null | Out-String
  if ($lsText -match [regex]::Escape($proj)) { $running = '(running)' }
} catch {}

$bar = ' ' * 58
Write-Host ""
Write-Host $bar -BackgroundColor $bg
Write-Host ("   {0,-55}" -f "$name  $running") -ForegroundColor White -BackgroundColor $bg
Write-Host $bar -BackgroundColor $bg
Write-Host ""
Write-Host ("  Folder  : {0}" -f $folder)
Write-Host ("  Branch  : {0}" -f $branch)
Write-Host ("  Project : {0}" -f $proj)
Write-Host ("  URL     : http://localhost:{0}" -f $port)
Write-Host ""
if ($name -eq 'PRODUCTION') {
  Write-Host "  >> This is PRODUCTION (the live client system). Be careful." -ForegroundColor Red
} else {
  Write-Host "  >> This is STAGING - safe to build, test, and break things." -ForegroundColor Yellow
}
Write-Host ""

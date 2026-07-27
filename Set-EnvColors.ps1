# Set-EnvColors.ps1 — stamp this folder's VS Code window with its environment colour.
#
#   powershell -ExecutionPolicy Bypass -File .\Set-EnvColors.ps1 -Env dev
#   powershell -ExecutionPolicy Bypass -File .\Set-EnvColors.ps1 -Env dev-scratch
#
# WHY THIS EXISTS
#   .vscode/settings.json is gitignored so each worktree keeps its own colour — but
#   nothing seeded it, so a new worktree got NO marker at all (the `live` worktree had
#   none for months) while `Which-Env.ps1` cheerfully announced it as PRODUCTION.
#   The themes are tracked in .vscode/env-themes/; this copies the right one into place.
#
# THE COLOUR CONVENTION
#   Cool  = your laptop. Nothing here can reach a client.
#   Warm  = the VPS. Real data.
#     dev           blue   #1e40af   your main local worktree
#     dev-scratch   teal   #0f766e   a second local worktree / parallel branch
#     staging       amber  #b45309   VPS staging      (use on the SERVER, via Remote-SSH)
#     prod          red    #7f1d1d   VPS production   (read-only; break-glass only)
#
#   Red used to mean "this laptop". It now means the live client system. That change is
#   the entire point: when a real production window is finally open, it must not look
#   like the window you have been typing in harmlessly for months.

[CmdletBinding()]
param(
  [Parameter(Mandatory = $true)]
  [ValidateSet('dev', 'dev-scratch', 'staging', 'prod')]
  [string]$Env
)

$ErrorActionPreference = 'Stop'

$fileMap = @{
  'dev'         = 'dev.json'
  'dev-scratch' = 'dev-scratch.json'
  'staging'     = 'staging-remote.json'
  'prod'        = 'prod-remote.json'
}

$src = Join-Path $PSScriptRoot ".vscode\env-themes\$($fileMap[$Env])"
$dstDir = Join-Path $PSScriptRoot '.vscode'
$dst = Join-Path $dstDir 'settings.json'

if (-not (Test-Path $src)) { throw "theme not found: $src" }

if (-not (Test-Path $dstDir)) { New-Item -ItemType Directory -Path $dstDir | Out-Null }
Copy-Item $src $dst -Force

Write-Host ""
Write-Host "  Applied '$Env' theme to $dst" -ForegroundColor Green
if ($Env -in @('staging', 'prod')) {
  Write-Host "  NOTE: this theme is meant for the VPS copy of the repo, opened over" -ForegroundColor Yellow
  Write-Host "        Remote-SSH. Applying it to a LOCAL folder makes a safe folder look" -ForegroundColor Yellow
  Write-Host "        like a dangerous one, which defeats the convention." -ForegroundColor Yellow
}
Write-Host "  Reload the window for it to take effect (Ctrl+Shift+P -> Developer: Reload Window)."
Write-Host ""

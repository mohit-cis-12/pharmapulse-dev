# Rotate-Secret.ps1
# Replace a secret (e.g. the OpenAI key) in BOTH the production and staging
# .env files, then recreate the services that use it so the new value takes
# effect. You generate the new key in the provider's dashboard; this swaps it in.
#
#   .\Rotate-Secret.ps1 -Key OPENAI_API_KEY            # prompts for the value (hidden)
#   .\Rotate-Secret.ps1 -Key OPENAI_API_KEY -Value sk-... -NoRestart
#
# A brief API blip is expected when the services recreate to pick up the new key.

param(
  [Parameter(Mandatory)][string]$Key,
  [string]$Value,
  [switch]$NoRestart
)

$ErrorActionPreference = 'Stop'
$prod = $PSScriptRoot
$staging = Join-Path (Split-Path $prod -Parent) 'pharmapulse-ci-staging'

if (-not $Value) {
  $sec = Read-Host "New value for $Key" -AsSecureString
  $bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($sec)
  try { $Value = [Runtime.InteropServices.Marshal]::PtrToStringAuto($bstr) }
  finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr) }
}
if ([string]::IsNullOrWhiteSpace($Value)) { Write-Host "No value given - aborting." -ForegroundColor Yellow; exit 0 }

function Update-EnvKey([string]$envPath, [string]$key, [string]$value) {
  if (-not (Test-Path $envPath)) { return $false }
  $found = $false
  $out = Get-Content $envPath | ForEach-Object {
    if ($_ -match "^\s*$([regex]::Escape($key))=") { $found = $true; "$key=$value" } else { $_ }
  }
  if (-not $found) { $out += "$key=$value" }
  Set-Content -Path $envPath -Value $out -Encoding utf8
  return $true
}

$prodEnv = Join-Path $prod 'pharma_ci\.env'
$stgEnv  = Join-Path $staging 'pharma_ci\.env'

if (Update-EnvKey $prodEnv $Key $Value) { Write-Host "Updated $Key in production .env." -ForegroundColor Green }
if (Test-Path $stgEnv) { if (Update-EnvKey $stgEnv $Key $Value) { Write-Host "Updated $Key in staging .env." -ForegroundColor Green } }

if ($NoRestart) { Write-Host "`n-NoRestart set: run will use the new value next time the services recreate." -ForegroundColor Yellow; exit 0 }

Write-Host "`nRecreating production services to apply the new value (brief blip)..." -ForegroundColor Cyan
Push-Location (Join-Path $prod 'pharma_ci')
try { docker compose up -d --force-recreate api celery_worker celery_beat } finally { Pop-Location }

# Recreate staging too only if its stack is currently running
$stgRunning = docker compose ls 2>$null | Select-String 'pharmaci_staging'
if ($stgRunning -and (Test-Path (Join-Path $staging 'pharma_ci'))) {
  Write-Host "Recreating staging services..." -ForegroundColor Cyan
  Push-Location (Join-Path $staging 'pharma_ci')
  try { docker compose up -d --force-recreate api celery_worker celery_beat } finally { Pop-Location }
}
Write-Host "`nDone. New $Key is live." -ForegroundColor Green

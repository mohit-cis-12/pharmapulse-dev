# Setup-Watchdog.ps1
# Registers a Scheduled Task that runs Watch-Production.ps1 every 5 minutes
# (health check + self-heal + email alert).
#
# Run once:   powershell -ExecutionPolicy Bypass -File .\Setup-Watchdog.ps1
# Remove it:  powershell -ExecutionPolicy Bypass -File .\Setup-Watchdog.ps1 -Remove

param([int]$EveryMinutes = 5, [switch]$Remove)

$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$taskName = 'CI Scientists - Health Watchdog'

if ($Remove) {
  if (Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue) {
    Unregister-ScheduledTask -TaskName $taskName -Confirm:$false
    Write-Host "Removed scheduled task '$taskName'." -ForegroundColor Green
  } else { Write-Host "No such task." -ForegroundColor Yellow }
  return
}

$script = Join-Path $root 'Watch-Production.ps1'
if (-not (Test-Path $script)) { Write-Host "Watch-Production.ps1 not found." -ForegroundColor Red; exit 1 }

$action = New-ScheduledTaskAction -Execute 'powershell.exe' `
  -Argument "-ExecutionPolicy Bypass -WindowStyle Hidden -File `"$script`""
$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date) `
  -RepetitionInterval (New-TimeSpan -Minutes $EveryMinutes) `
  -RepetitionDuration (New-TimeSpan -Days 3650)
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
  -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Minutes 10) `
  -MultipleInstances IgnoreNew
$principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" `
  -LogonType Interactive -RunLevel Limited

Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger `
  -Settings $settings -Principal $principal -Force | Out-Null

Write-Host "Registered '$taskName' (every $EveryMinutes min)." -ForegroundColor Green
Write-Host "Verify email works now:  .\Watch-Production.ps1 -TestEmail" -ForegroundColor DarkGray

# Setup-Backups.ps1
# Registers a daily Scheduled Task that runs Backup-Production.ps1 (DB + MinIO ->
# OneDrive, off-site).
#
# Run once:   powershell -ExecutionPolicy Bypass -File .\Setup-Backups.ps1
#   ... -At 02:30        # change the time (default 02:30)
# Remove it:  powershell -ExecutionPolicy Bypass -File .\Setup-Backups.ps1 -Remove

param([string]$At = '02:30', [switch]$Remove)

$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$taskName = 'CI Scientists - Daily Backup'

if ($Remove) {
  if (Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue) {
    Unregister-ScheduledTask -TaskName $taskName -Confirm:$false
    Write-Host "Removed scheduled task '$taskName'." -ForegroundColor Green
  } else { Write-Host "No such task." -ForegroundColor Yellow }
  return
}

$script = Join-Path $root 'Backup-Production.ps1'
if (-not (Test-Path $script)) { Write-Host "Backup-Production.ps1 not found." -ForegroundColor Red; exit 1 }

$action = New-ScheduledTaskAction -Execute 'powershell.exe' `
  -Argument "-ExecutionPolicy Bypass -WindowStyle Hidden -File `"$script`""
$trigger = New-ScheduledTaskTrigger -Daily -At $At
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
  -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Hours 2)
$principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" `
  -LogonType Interactive -RunLevel Limited

Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger `
  -Settings $settings -Principal $principal -Force | Out-Null

Write-Host "Registered '$taskName' (daily at $At)." -ForegroundColor Green
Write-Host "Run it now to test:  Start-ScheduledTask -TaskName '$taskName'" -ForegroundColor DarkGray

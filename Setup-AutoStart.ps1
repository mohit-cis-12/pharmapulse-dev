# Setup-AutoStart.ps1
# Registers a Scheduled Task so PRODUCTION comes back automatically after a
# reboot / Windows Update: at logon it runs Start-Production.ps1 -Unattended
# (which starts Docker if needed, brings the backend up, and starts the tunnel).
#
# Run once:   powershell -ExecutionPolicy Bypass -File .\Setup-AutoStart.ps1
# Remove it:  powershell -ExecutionPolicy Bypass -File .\Setup-AutoStart.ps1 -Remove
#
# Note: the tunnel is still a quick tunnel, so the URL changes after a reboot.
# A named-tunnel Windows service (permanent URL) is the full fix - see DOCS.

param([switch]$Remove)

$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$taskName = 'CI Scientists - Production autostart'

if ($Remove) {
  if (Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue) {
    Unregister-ScheduledTask -TaskName $taskName -Confirm:$false
    Write-Host "Removed scheduled task '$taskName'." -ForegroundColor Green
  } else { Write-Host "No such task." -ForegroundColor Yellow }
  return
}

$script = Join-Path $root 'Start-Production.ps1'
if (-not (Test-Path $script)) { Write-Host "Start-Production.ps1 not found next to this script." -ForegroundColor Red; exit 1 }

$action = New-ScheduledTaskAction -Execute 'powershell.exe' `
  -Argument "-ExecutionPolicy Bypass -WindowStyle Hidden -File `"$script`" -Unattended"

$trigger = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERNAME"
try { $trigger.Delay = 'PT1M' } catch {}   # give Docker Desktop ~1 min to come up first

$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
  -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Hours 1)

$principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" `
  -LogonType Interactive -RunLevel Limited

Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger `
  -Settings $settings -Principal $principal -Force | Out-Null

Write-Host "Registered scheduled task '$taskName' (runs at logon)." -ForegroundColor Green
Write-Host "Test it now without rebooting:" -ForegroundColor DarkGray
Write-Host "  Start-ScheduledTask -TaskName '$taskName'" -ForegroundColor DarkGray
Write-Host "Remove it:" -ForegroundColor DarkGray
Write-Host "  .\Setup-AutoStart.ps1 -Remove" -ForegroundColor DarkGray

# Watch-Production.ps1
# One health check of PRODUCTION. If it's down, try a single gentle self-heal
# ('docker compose up -d' - the same safe reconcile that recovered the real
# outage), then email an alert if it's still down. Emails a "recovered" notice
# when it comes back. De-dupes via a small state file so you don't get spammed.
#
# Runs every 5 min via the "CI Scientists - Health Watchdog" scheduled task
# (Setup-Watchdog.ps1). Uses the Gmail SMTP creds already in pharma_ci/.env.
#
#   .\Watch-Production.ps1 -TestEmail     # send a test alert now (verify email works)
#   .\Watch-Production.ps1 -NoSelfHeal    # alert only, don't try to restart

param(
  [string]$HealthUrl = 'http://127.0.0.1:8000/health',   # 127.0.0.1, not localhost (avoids an IPv6 ::1 stall)
  [switch]$NoSelfHeal,
  [switch]$TestEmail
)

# 'Continue': docker emits stderr that PowerShell 5.1 would otherwise turn into a
# terminating error head-less; we decide health explicitly via Test-Healthy.
$ErrorActionPreference = 'Continue'
$root      = $PSScriptRoot
$composeDir = Join-Path $root 'pharma_ci'
$envPath   = Join-Path $composeDir '.env'
$stateFile = Join-Path $root '.watchdog-state'
$outLog    = Join-Path $root 'cloudflared-quick.out.log'
$errLog    = Join-Path $root 'cloudflared-quick.err.log'
$tunnelUrlFile = Join-Path $root '.tunnel-url'

function Read-DotEnv($path) {
  $h = @{}
  if (Test-Path $path) { Get-Content $path | ForEach-Object { if ($_ -match '^\s*([A-Z0-9_]+)=(.*)$') { $h[$Matches[1]] = $Matches[2].Trim() } } }
  return $h
}
$cfg = Read-DotEnv $envPath
$smtpHost = $cfg['SMTP_HOST']; $smtpPort = $cfg['SMTP_PORT']
$smtpUser = $cfg['SMTP_USER']; $smtpPass = $cfg['SMTP_PASSWORD']
$smtpFrom = if ($cfg['SMTP_FROM']) { $cfg['SMTP_FROM'] } else { $smtpUser }
$recipient = if ($cfg['HEALTH_ALERT_RECIPIENTS']) { $cfg['HEALTH_ALERT_RECIPIENTS'] } elseif ($cfg['ADMIN_EMAIL']) { $cfg['ADMIN_EMAIL'] } else { $smtpFrom }

function Send-Alert($subject, $body) {
  if (-not $smtpUser -or -not $smtpPass) { Write-Host "SMTP not configured in .env - cannot email."; return $false }
  try {
    $msg = New-Object System.Net.Mail.MailMessage
    $msg.From = $smtpFrom
    foreach ($r in ($recipient -split ',')) { if ($r.Trim()) { $msg.To.Add($r.Trim()) } }
    $msg.Subject = $subject
    $msg.Body = $body
    $client = New-Object System.Net.Mail.SmtpClient($smtpHost, [int]$smtpPort)
    $client.EnableSsl = $true
    $client.Credentials = New-Object System.Net.NetworkCredential($smtpUser, $smtpPass)
    $client.Send($msg)
    Write-Host "Alert emailed to $recipient." -ForegroundColor Green
    return $true
  } catch { Write-Host "Email failed: $($_.Exception.Message)" -ForegroundColor Red; return $false }
}

if ($TestEmail) {
  Send-Alert "CI Scientists watchdog - TEST" "This is a test alert from Watch-Production.ps1 at $(Get-Date). If you got this, alerting works."
  return
}

# Keep the public (quick) tunnel alive, and email the current team URL whenever it
# changes - so you always know the link to forward, even after a reboot.
function Ensure-Tunnel {
  $cf = Get-Process cloudflared -ErrorAction SilentlyContinue
  if (-not $cf) {
    $cfCmd = Get-Command cloudflared -ErrorAction SilentlyContinue
    if ($cfCmd) {
      foreach ($f in @($outLog, $errLog)) { if (Test-Path $f) { Remove-Item $f -Force -ErrorAction SilentlyContinue } }
      Start-Process -FilePath $cfCmd.Source -ArgumentList @('tunnel', '--url', 'http://127.0.0.1:8000') `
        -WindowStyle Hidden -RedirectStandardOutput $outLog -RedirectStandardError $errLog
      Start-Sleep -Seconds 8
    }
  }
  $url = $null
  if (Test-Path $errLog) {
    $m = Select-String -Path $errLog -Pattern 'https://[a-z0-9-]+\.trycloudflare\.com' -ErrorAction SilentlyContinue | Select-Object -Last 1
    if ($m) { $url = $m.Matches[0].Value }
  }
  $last = if (Test-Path $tunnelUrlFile) { (Get-Content $tunnelUrlFile -Raw).Trim() } else { '' }
  if ($url -and $url -ne $last) {
    Send-Alert "CI Scientists - team URL (updated)" "The current team URL is:`n`n$url`n`nShare this with your team. (A quick-tunnel URL changes when the tunnel restarts; you'll get a fresh email each time it does.)" | Out-Null
    Set-Content $tunnelUrlFile $url
  }
}
Ensure-Tunnel

# Use curl.exe (built into Windows) - reliable & fast head-less, unlike
# Invoke-WebRequest which can stall on proxy/IPv6 detection under Task Scheduler.
function Test-Healthy { (& curl.exe -s -o NUL --max-time 8 -w "%{http_code}" $HealthUrl 2>$null) -eq '200' }

$prev = if (Test-Path $stateFile) { (Get-Content $stateFile -Raw).Trim() } else { 'up' }
$now  = Get-Date -Format "yyyy-MM-dd HH:mm:ss"

if (Test-Healthy) {
  if ($prev -eq 'down') { Send-Alert "CI Scientists PRODUCTION recovered" "Production /health is OK again at $now." | Out-Null }
  Set-Content $stateFile 'up'
  Write-Host "$now  healthy."
  return
}

# Unhealthy ---------------------------------------------------------------
Write-Host "$now  health check FAILED." -ForegroundColor Yellow
$healed = $false
if (-not $NoSelfHeal) {
  Write-Host "Attempting self-heal (docker compose up -d)..." -ForegroundColor Yellow
  Push-Location $composeDir
  try { docker compose up -d *> $null } finally { Pop-Location }
  Start-Sleep -Seconds 20
  if (Test-Healthy) { $healed = $true }
}

if ($healed) {
  Set-Content $stateFile 'up'
  if ($prev -eq 'down') { Send-Alert "CI Scientists PRODUCTION recovered (self-healed)" "Production was down and the watchdog restarted it. /health OK at $now." | Out-Null }
  Write-Host "$now  self-healed - healthy again." -ForegroundColor Green
  return
}

# Still down -> alert once on the down transition
if ($prev -ne 'down') {
  Send-Alert "CI Scientists PRODUCTION is DOWN" "Production /health is NOT responding as of $now and a self-heal attempt did not fix it. Check the server: open the PRODUCTION desktop icon, or run 'cd pharma_ci; docker compose logs api'." | Out-Null
}
Set-Content $stateFile 'down'
Write-Host "$now  STILL DOWN - alerted." -ForegroundColor Red

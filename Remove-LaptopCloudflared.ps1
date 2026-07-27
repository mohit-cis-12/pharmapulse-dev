# Removes the Cloudflared Windows service + binary from this laptop so it can
# no longer connect as a tunnel replica alongside the VPS.
# Double-click this file (or right-click -> Run with PowerShell) and approve
# the Windows permission prompt -- it will elevate itself automatically.

$ErrorActionPreference = 'Stop'

$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)

if (-not $isAdmin) {
    Write-Host "Requesting administrator permission..."
    Start-Process -FilePath "powershell.exe" -ArgumentList "-NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`"" -Verb RunAs
    exit
}

Write-Host "Running as Administrator. Removing Cloudflared..." -ForegroundColor Cyan

try {
    Stop-Service -Name Cloudflared -Force -ErrorAction SilentlyContinue
    Write-Host "Stopped Cloudflared service."
} catch {
    Write-Host "Stop-Service: $($_.Exception.Message)"
}

$exe = "C:\Program Files (x86)\cloudflared\cloudflared.exe"
if (Test-Path $exe) {
    & $exe service uninstall
    Write-Host "Uninstalled Cloudflared Windows service."
}

if (Test-Path "C:\Program Files (x86)\cloudflared") {
    Remove-Item -Recurse -Force "C:\Program Files (x86)\cloudflared" -ErrorAction SilentlyContinue
    Write-Host "Removed cloudflared install directory."
}

Write-Host ""
Write-Host "=== Verification ===" -ForegroundColor Cyan
$svc = Get-Service -Name Cloudflared -ErrorAction SilentlyContinue
if ($svc) { Write-Host "STILL PRESENT: $($svc.Status)" -ForegroundColor Red } else { Write-Host "Service: gone (good)" -ForegroundColor Green }

$cmd = Get-Command cloudflared -ErrorAction SilentlyContinue
if ($cmd) { Write-Host "STILL PRESENT: $($cmd.Source)" -ForegroundColor Red } else { Write-Host "Binary: gone (good)" -ForegroundColor Green }

Write-Host ""
Write-Host "Done. This window will close in 15 seconds." -ForegroundColor Cyan
Start-Sleep -Seconds 15

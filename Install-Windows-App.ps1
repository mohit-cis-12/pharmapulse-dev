<#
.SYNOPSIS
Installs dependencies (Node.js, npm, Ollama, Gemma) and builds the CI Scientists as a Windows Desktop Application.
#>

Write-Host "==============================================" -ForegroundColor Cyan
Write-Host "    CI Scientists - Windows Setup & Installer    " -ForegroundColor Cyan
Write-Host "==============================================" -ForegroundColor Cyan
Write-Host ""

# 1. Check & Install Node.js
Write-Host "[1/5] Checking Node.js installation..." -ForegroundColor Yellow
if (-not (Get-Command "node" -ErrorAction SilentlyContinue)) {
    Write-Host "Node.js not found. Installing via Winget..."
    winget install OpenJS.NodeJS -e --silent
    Write-Host "Node.js installed. Please restart this script to reload path variables." -ForegroundColor Red
    exit
} else {
    $nodeVer = node -v
    Write-Host "Node.js is installed ($nodeVer)." -ForegroundColor Green
}

# 2. Check & Install Ollama
Write-Host "`n[2/5] Checking Ollama installation..." -ForegroundColor Yellow
if (-not (Get-Command "ollama" -ErrorAction SilentlyContinue)) {
    Write-Host "Ollama not found. Installing via Winget..."
    winget install Ollama.Ollama -e --silent
    Write-Host "Ollama installed. Starting Ollama server..."
    Start-Process "ollama" -ArgumentList "serve" -WindowStyle Hidden
    Start-Sleep -Seconds 5
} else {
    Write-Host "Ollama is installed." -ForegroundColor Green
}

# 3. Pull Gemma Model
Write-Host "`n[3/5] Pulling Gemma model in Ollama (This may take a few minutes)..." -ForegroundColor Yellow
# Run silently, assuming user wants gemma. Change to gemma:2b or gemma:7b based on preference.
ollama pull gemma
Write-Host "Gemma model is ready." -ForegroundColor Green

# 4. Install Application Dependencies
Write-Host "`n[4/5] Installing Application Dependencies..." -ForegroundColor Yellow
npm install

# 5. Build the Windows Executable (.exe)
Write-Host "`n[5/5] Building the Windows Executable (.exe)..." -ForegroundColor Yellow
npm run build:windows

Write-Host "`n==============================================" -ForegroundColor Cyan
Write-Host "Installation and Build Complete!" -ForegroundColor Green
Write-Host "You can find your Windows .exe setup file in the 'dist-electron' folder." -ForegroundColor White
Write-Host "Double click it to install the app permanently on your Windows machine." -ForegroundColor White
Write-Host "==============================================" -ForegroundColor Cyan
Pause

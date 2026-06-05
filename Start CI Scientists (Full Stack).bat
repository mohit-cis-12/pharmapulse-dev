@echo off
cd /d "%~dp0"
title CI Scientists - Full Stack

:: ---------------------------------------------------------------------------
::  Brings up the whole system: the Dockerized CI backend + the desktop app.
::  Requires Docker Desktop to be installed and running.
::  (For the frontend only, use "Start CI Scientists.bat" instead.)
:: ---------------------------------------------------------------------------

echo [CI Scientists] Checking Docker...
docker info >nul 2>&1
if errorlevel 1 (
    echo.
    echo [ERROR] Docker is not running. Start Docker Desktop, wait for it to
    echo         finish starting, then run this script again.
    echo.
    pause
    exit /b 1
)

:: Create the backend .env from the template on first run.
if not exist "pharma_ci\.env" (
    echo [CI Scientists] Creating pharma_ci\.env from template...
    copy "pharma_ci\.env.example" "pharma_ci\.env" >nul
)

echo [CI Scientists] Building and starting the backend stack.
echo [CI Scientists] The first run downloads images and installs packages - this can take several minutes.
pushd pharma_ci
docker compose up -d --build
if errorlevel 1 (
    echo.
    echo [ERROR] docker compose failed - see the output above.
    echo         A flaky connection can interrupt the build; just run this script again to resume.
    popd
    pause
    exit /b 1
)
popd

echo [CI Scientists] Waiting for the backend API to come online...
set /a tries=0
:waitloop
curl -s -o nul http://localhost:8000/health
if not errorlevel 1 goto apiready
set /a tries+=1
if %tries% geq 90 (
    echo [WARN] API did not respond after ~3 minutes. Continuing anyway.
    echo        Inspect it with:  cd pharma_ci ^&^& docker compose logs
    goto frontend
)
timeout /t 2 /nobreak >nul
goto waitloop
:apiready
echo [CI Scientists] Backend API is online at http://localhost:8000

:: Quick FreshRSS reachability probe (informational only - it polls feeds on
:: its own internal cron, so the frontend doesn't need to wait for it).
curl -s -o nul http://localhost:8081/
if not errorlevel 1 (
    echo [CI Scientists] FreshRSS feed aggregator is up at http://localhost:8081
) else (
    echo [CI Scientists] FreshRSS not yet reachable - it will keep starting in the background.
)

:frontend
if not exist "node_modules" (
    echo [CI Scientists] First run - installing frontend dependencies...
    npm install
    echo.
)

:: Start the Vite dev server in its own window so you can see errors / stop it.
start "CI Scientists - Server" cmd /k "npm run dev"

echo [CI Scientists] Starting frontend, please wait...
timeout /t 5 /nobreak >nul

:: Launch the desktop app. Open the "CI Pipeline" tab in the sidebar to reach
:: the backend dashboard.
echo [CI Scientists] Opening the desktop app...
npm run electron:start

exit

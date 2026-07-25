@echo off
setlocal enabledelayedexpansion
title CI Scientists (PharmaPulse CI) - Install and Run
cd /d "%~dp0"

echo ============================================================
echo  CI Scientists (PharmaPulse CI) - Install and Run
echo ============================================================
echo  This brings the whole stack up on a fresh machine that
echo  already has Docker Desktop installed and running.
echo  Safe to re-run any time - it never deletes data.
echo ============================================================
echo.

rem --- 1. Docker check ------------------------------------------------------
echo [1/5] Checking Docker...
docker info >nul 2>&1
if errorlevel 1 (
    echo.
    echo ERROR: Docker does not appear to be running.
    echo   - Install Docker Desktop from https://www.docker.com/products/docker-desktop/
    echo   - Start it and wait until it says "Docker Desktop is running"
    echo   - Then re-run this file.
    echo.
    pause
    exit /b 1
)
echo   OK - Docker is running.
echo.

rem --- 2. .env check ---------------------------------------------------------
echo [2/5] Checking configuration (pharma_ci\.env)...
if not exist "pharma_ci\.env" (
    echo.
    echo ERROR: pharma_ci\.env is missing.
    echo   Copy the .env file you were given separately into:
    echo     %~dp0pharma_ci\.env
    echo   then re-run this file.
    echo   (Do NOT commit .env to git - it holds real credentials.)
    echo.
    pause
    exit /b 1
)
echo   OK - pharma_ci\.env found.
echo.

rem --- 3. OneDrive/cloud-sync path warning ------------------------------------
echo %cd% | findstr /i /c:"onedrive" /c:"dropbox" /c:"google drive" >nul
if not errorlevel 1 (
    echo WARNING: this folder looks like it is inside a OneDrive/Dropbox/Google
    echo          Drive synced path. Docker bind-mounts this folder directly, and
    echo          cloud-sync placeholder files silently break that mount.
    echo          Move this folder to a plain local path (e.g. C:\Dev\pharmapulse-ci)
    echo          before continuing if you hit strange file-not-found errors.
    echo.
)

rem --- 4. Frontend build (only if missing) ------------------------------------
echo [3/5] Checking web app build...
if not exist "dist\index.html" (
    echo   dist\ not found - building the web app...
    where npm >nul 2>&1
    if errorlevel 1 (
        echo   npm not found - attempting to install Node.js LTS via winget...
        where winget >nul 2>&1
        if errorlevel 1 (
            echo.
            echo ERROR: npm not found and winget is not available either.
            echo   Install Node.js 20 LTS or newer yourself from
            echo   https://nodejs.org/  then re-run this file.
            echo.
            pause
            exit /b 1
        )
        winget install -e --id OpenJS.NodeJS.LTS --accept-package-agreements --accept-source-agreements --silent
        if errorlevel 1 (
            echo.
            echo ERROR: automatic Node.js install failed. Install it yourself from
            echo   https://nodejs.org/  then re-run this file.
            echo.
            pause
            exit /b 1
        )
        echo.
        echo Node.js was just installed. This window's PATH won't see it until a
        echo fresh window is opened, so close this one and run Install-And-Run.bat
        echo again - it will pick up npm and continue automatically.
        echo.
        pause
        exit /b 0
    )
    if not exist "node_modules" (
        call npm install
        if errorlevel 1 goto :npmfail
    )
    call npm run build
    if errorlevel 1 goto :npmfail
) else (
    echo   OK - dist\ already built.
)
echo.
goto :afterbuild
:npmfail
echo.
echo ERROR: building the web app failed - see the output above.
pause
exit /b 1
:afterbuild

rem --- 5. Bring up the backend stack -------------------------------------------
echo [4/5] Starting the backend stack (build + start + migrate + seed)...
echo       First run downloads images and installs packages - this can take
echo       several minutes. It is idempotent, so re-running is always safe.
echo.
pushd pharma_ci
docker compose up -d --build
if errorlevel 1 (
    popd
    echo.
    echo ERROR: docker compose failed - see the output above.
    echo   For a clearer error, try:
    echo     cd pharma_ci ^&^& docker compose build --no-cache --progress=plain
    echo.
    pause
    exit /b 1
)
popd
echo.

rem --- 6. Wait for the API to become healthy ------------------------------------
echo [5/5] Waiting for the API to become healthy (this includes the one-shot
echo       "init" step: DB migration + seeding ~1000 sources)...
set HEALTHY=0
for /l %%i in (1,1,120) do (
    curl -s -o nul -w "%%{http_code}" http://localhost:8000/health > "%TEMP%\ci_health.txt" 2>nul
    set /p CODE=<"%TEMP%\ci_health.txt"
    if "!CODE!"=="200" (
        set HEALTHY=1
        goto :healthdone
    )
    <nul set /p =.
    timeout /t 5 /nobreak >nul
)
:healthdone
echo.
if "!HEALTHY!"=="1" (
    echo   OK - API is healthy.
) else (
    echo   The API did not respond within 10 minutes.
    echo   This can be normal on a slow first pull - check:
    echo     cd pharma_ci ^&^& docker compose logs init
    echo     cd pharma_ci ^&^& docker compose logs api
    echo   Then just re-run this file - it is safe and idempotent.
)
echo.

echo ============================================================
echo  Done.
echo    Web app:    http://localhost:8000
echo    API docs:   http://localhost:8000/docs
echo    MinIO:      http://localhost:9001
echo    Flower:     http://localhost:5555
echo    FreshRSS:   http://localhost:8081   (first run needs its own setup
echo                wizard - see pharma_ci/RUN.md)
echo ============================================================
echo.
start http://localhost:8000
pause

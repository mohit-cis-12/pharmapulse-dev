@echo off
cd /d "%~dp0"
title CI Scientists

:: Install dependencies on first run
if not exist "node_modules" (
    echo [CI Scientists] First run - installing dependencies...
    npm install
    echo.
)

:: Start the Vite dev server in a separate window (keep it open to see errors / stop it)
start "CI Scientists - Server" cmd /k "npm run dev"

:: Give Vite a few seconds to bind the port
echo [CI Scientists] Starting server, please wait...
timeout /t 5 /nobreak > nul

:: Launch the app in the Electron desktop window (NOT a browser tab).
:: Electron is what provides the SQLite database that saves your history & settings.
:: Running this in a plain browser means nothing gets saved between refreshes.
echo [CI Scientists] Opening the desktop app...
npm run electron:start

exit

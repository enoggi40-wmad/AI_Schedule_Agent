@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0" || exit /b 1
rem Beta: API (127.0.0.1:8600) and screens (127.0.0.1:8601), this computer only. Never the live app's data.
set "PATH=%~dp0.node;%PATH%"
set "NEXT_TELEMETRY_DISABLED=1"
where node >nul 2>nul || (echo Node.js is missing: .node folder or nodejs.org& pause& exit /b 1)
cd web || exit /b 1
if not exist "node_modules\next" (call npm ci || (pause& exit /b 1))
call npm run build || (pause& exit /b 1)
cd ..
start "Beta API - close to stop" cmd /c .\Start_Api.bat
echo.
echo Open http://127.0.0.1:8601    Stop: Ctrl+C here, and close the "Beta API" window
cd web
call npm run start
if errorlevel 1 pause

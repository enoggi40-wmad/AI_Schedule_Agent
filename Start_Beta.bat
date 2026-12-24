@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0" || exit /b 1
rem Beta: API (127.0.0.1:8600) and screens (127.0.0.1:8601). Never the live app's data.
rem From outside only through the address in data\public_host.txt, and only with an invite. Without that file: this computer only.
set "BETA_PUBLIC_HOST="
if exist "data\public_host.txt" set /p BETA_PUBLIC_HOST=<"data\public_host.txt"
set "PATH=%~dp0.node;%PATH%"
set "NEXT_TELEMETRY_DISABLED=1"
where node >nul 2>nul || (echo Node.js is missing: .node folder or nodejs.org& pause& exit /b 1)
cd web || exit /b 1
if not exist "node_modules\next" (call npm ci || (pause& exit /b 1))
call npm run build || (pause& exit /b 1)
cd ..
start "Beta API - close to stop" /min cmd /c .\Start_Api.bat
echo.
echo Open http://127.0.0.1:8601    Stop: Ctrl+C here, and close the "Beta API" window
cd web
call npm run start
if errorlevel 1 pause

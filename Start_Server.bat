@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0" || exit /b 1
set "AI_SCHEDULE_NO_LOGIN="
set "PY=python"
if exist "%USERPROFILE%\.venv\Scripts\python.exe" set "PY=%USERPROFILE%\.venv\Scripts\python.exe"
if exist "%~dp0.venv\Scripts\python.exe" set "PY=%~dp0.venv\Scripts\python.exe"
git pull --ff-only
if errorlevel 1 echo [WARN] git pull failed. Starting with the current code.
"%PY%" set_password.py --if-missing
if errorlevel 1 (echo [ERROR] Password was not set.& pause& exit /b 1)
"%PY%" server_prereqs.py
rem Starts the app and starts it again if it stops; the log is data\logs\server.log (this computer only).
"%PY%" server_supervisor.py
if errorlevel 1 pause

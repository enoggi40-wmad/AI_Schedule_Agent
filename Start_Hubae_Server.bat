@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0" || exit /b 1
rem 12-18: the second app (for the junior). Same code, its own data (data\hubae), port 8507, address ...ts.net:8443. No password.
set "AI_SCHEDULE_INSTANCE=hubae"
set "AI_SCHEDULE_NO_LOGIN="
set "TODO_AGENT_DB_PATH="
set "PY=python"
if exist "%USERPROFILE%\.venv\Scripts\python.exe" set "PY=%USERPROFILE%\.venv\Scripts\python.exe"
if exist "%~dp0.venv\Scripts\python.exe" set "PY=%~dp0.venv\Scripts\python.exe"
"%PY%" server_prereqs.py
rem Log: data\hubae\logs\server.log (this computer only).
"%PY%" server_supervisor.py
if errorlevel 1 pause

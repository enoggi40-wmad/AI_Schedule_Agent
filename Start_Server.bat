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
"%PY%" server_prereqs.py
"%PY%" set_password.py --if-missing
if errorlevel 1 (echo [ERROR] Password was not set.& pause& exit /b 1)
"%PY%" -m streamlit run app.py --server.address 127.0.0.1 --server.port 8506 --server.headless true
if errorlevel 1 pause

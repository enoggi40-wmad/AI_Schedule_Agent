@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0" || exit /b 1
set "PYTHONUTF8=1"
set "TODO_AGENT_DB_PATH="
".venv-api\Scripts\python.exe" -m api.set_kakao %*
pause

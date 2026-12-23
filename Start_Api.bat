@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0" || exit /b 1
rem Beta API: this computer only (127.0.0.1:8600). Data: data\devices of this folder. Never the live app's data.
set "PYTHONUTF8=1"
set "TODO_AGENT_DB_PATH="
if not exist ".venv-api\Scripts\python.exe" (
  python -m venv .venv-api || (pause& exit /b 1)
  ".venv-api\Scripts\python.exe" -m pip install -r requirements-api.txt || (pause& exit /b 1)
)
echo Open http://127.0.0.1:8600/docs    Stop: Ctrl+C
".venv-api\Scripts\python.exe" -m api
if errorlevel 1 pause

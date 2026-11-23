@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0.."
if exist "%USERPROFILE%\.venv\Scripts\python.exe" (
  set "PYTHON=%USERPROFILE%\.venv\Scripts\python.exe"
) else (
  set "PYTHON=python"
)
"%PYTHON%" "evaluation_pilot\pilot_compare.py" --local-only
pause

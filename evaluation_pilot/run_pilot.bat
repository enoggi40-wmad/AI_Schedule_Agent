@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0.."
echo ===========================================
echo   AI Schedule Agent - 10-case Pilot Test
echo ===========================================
echo.
if exist "%USERPROFILE%\.venv\Scripts\python.exe" (
  set "PYTHON=%USERPROFILE%\.venv\Scripts\python.exe"
) else (
  set "PYTHON=python"
)
"%PYTHON%" "evaluation_pilot\pilot_compare.py" --with-gpt
if errorlevel 1 (
  echo.
  echo [ERROR] Check messages above. Use run_dry_run.bat first.
)
echo.
pause

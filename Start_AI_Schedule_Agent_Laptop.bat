@echo off
setlocal
chcp 65001 >nul
TITLE AI Personal Schedule Agent - Laptop

REM Laptop project directory
set "PROJECT=C:\Users\wj100\AI_Schedule_Agent_v27"

if not exist "%PROJECT%\app.py" (
    echo [ERROR] Cannot find app.py in:
    echo %PROJECT%
    echo.
    echo Edit the PROJECT path in this BAT file if your folder has moved.
    pause
    exit /b 1
)

cd /d "%PROJECT%"

REM Prefer a project-local virtual environment, then the laptop's existing venv.
set "PYTHON="
if exist "%PROJECT%\.venv\Scripts\python.exe" set "PYTHON=%PROJECT%\.venv\Scripts\python.exe"
if not defined PYTHON if exist "C:\Users\wj100\.venv\Scripts\python.exe" set "PYTHON=C:\Users\wj100\.venv\Scripts\python.exe"

if defined PYTHON goto run_app

where python >nul 2>&1
if not errorlevel 1 (
    set "PYTHON=python"
    goto run_app
)
where py >nul 2>&1
if not errorlevel 1 (
    set "PYTHON=py"
    goto run_app
)

echo [ERROR] Python was not found.
echo Check your Python installation or the virtual environment path.
pause
exit /b 1

:run_app
echo ==============================================
echo   AI Personal Schedule Agent
echo ==============================================
echo Project: %PROJECT%
echo Python:  %PYTHON%
echo.
echo Starting Streamlit. Keep this window open.
echo Press Ctrl+C to stop the app.
echo.
"%PYTHON%" -m streamlit run app.py --server.headless false

if errorlevel 1 (
    echo.
    echo [ERROR] Streamlit did not start.
    echo If Streamlit is missing, install it into the selected Python environment.
    pause
)
endlocal

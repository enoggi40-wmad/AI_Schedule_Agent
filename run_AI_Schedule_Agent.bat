@echo off
setlocal

REM Place this BAT file next to app.py in the AI_Schedule_Agent folder.
REM Resolve the project directory from this BAT file's location.
set "PROJECT=%~dp0"
cd /d "%PROJECT%"

if not exist "app.py" (
    echo [ERROR] Cannot find app.py in:
    echo %PROJECT%
    echo.
    echo Put this BAT file in the same folder as app.py.
    pause
    exit /b 1
)

REM Prefer a virtual environment in the project, then one in the user home.
if exist "%PROJECT%.venv\Scripts\python.exe" (
    set "PYTHON_EXE=%PROJECT%.venv\Scripts\python.exe"
    goto :run
)
if exist "%PROJECT%venv\Scripts\python.exe" (
    set "PYTHON_EXE=%PROJECT%venv\Scripts\python.exe"
    goto :run
)
if exist "%USERPROFILE%\.venv\Scripts\python.exe" (
    set "PYTHON_EXE=%USERPROFILE%\.venv\Scripts\python.exe"
    goto :run
)

where py >nul 2>&1
if not errorlevel 1 (
    echo [INFO] Starting with Python Launcher...
    py -3 -m streamlit run app.py
    goto :finished
)

where python >nul 2>&1
if not errorlevel 1 (
    echo [INFO] Starting with Python on PATH...
    python -m streamlit run app.py
    goto :finished
)

echo [ERROR] Python was not found.
echo Install Python or create a virtual environment.
pause
exit /b 1

:run
echo [INFO] Project: %PROJECT%
echo [INFO] Python: %PYTHON_EXE%
echo [INFO] Starting Streamlit...
"%PYTHON_EXE%" -m streamlit run app.py

:finished
if errorlevel 1 (
    echo.
    echo [ERROR] App failed to start. Check the messages above.
) else (
    echo.
    echo [INFO] App stopped.
)
pause
endlocal

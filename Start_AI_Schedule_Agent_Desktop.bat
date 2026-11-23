@echo off
setlocal
chcp 65001 >nul

title AI Personal Schedule Agent - Desktop
set "PROJECT=D:\GitHub\AI_Schedule_Agent"

echo ============================================
echo   AI Personal Schedule Agent - Desktop
echo ============================================
echo.

if not exist "%PROJECT%\app.py" (
    echo [ERROR] app.py was not found in:
    echo %PROJECT%
    echo.
    echo Check the PROJECT path in this BAT file.
    pause
    exit /b 1
)

cd /d "%PROJECT%"
echo [OK] Project: %CD%
echo.

if exist "%PROJECT%\.venv\Scripts\python.exe" (
    set "PYEXE=%PROJECT%\.venv\Scripts\python.exe"
    goto run_local
)
if exist "%PROJECT%\venv\Scripts\python.exe" (
    set "PYEXE=%PROJECT%\venv\Scripts\python.exe"
    goto run_local
)

where py >nul 2>&1
if not errorlevel 1 (
    py -3 -c "import streamlit" >nul 2>&1
    if not errorlevel 1 goto run_py
)

where python >nul 2>&1
if not errorlevel 1 (
    python -c "import streamlit" >nul 2>&1
    if not errorlevel 1 goto run_python
)

echo [ERROR] Could not find Python with Streamlit installed.
echo.
echo Install the project requirements, for example:
echo   py -3 -m pip install -r requirements.txt
echo.
echo Or create a project virtual environment and install requirements.
pause
exit /b 1

:run_local
"%PYEXE%" -c "import streamlit" >nul 2>&1
if errorlevel 1 goto missing_streamlit

echo [OK] Using project Python: %PYEXE%
echo [START] Streamlit app.py
echo.
"%PYEXE%" -m streamlit run app.py
if errorlevel 1 goto failed
exit /b 0

:run_py
echo [OK] Using Python launcher: py -3
echo [START] Streamlit app.py
echo.
py -3 -m streamlit run app.py
if errorlevel 1 goto failed
exit /b 0

:run_python
echo [OK] Using python from PATH
echo [START] Streamlit app.py
echo.
python -m streamlit run app.py
if errorlevel 1 goto failed
exit /b 0

:missing_streamlit
echo [ERROR] Streamlit is not installed in the project Python environment.
echo.
echo Run:
echo   "%PYEXE%" -m pip install -r requirements.txt
pause
exit /b 1

:failed
echo.
echo [ERROR] The app stopped with an error. See the messages above.
pause
exit /b 1

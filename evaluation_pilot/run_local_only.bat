@echo off
setlocal
chcp 65001 >nul
set "EXIT_CODE=1"
for %%I in ("%~dp0.") do set "PROJECT=%%~fI"

:find_project
if exist "%PROJECT%\app.py" if exist "%PROJECT%\evaluation_pilot\pilot_compare.py" goto project_found
for %%I in ("%PROJECT%\..") do set "PARENT=%%~fI"
if /i "%PARENT%"=="%PROJECT%" (
  echo [ERROR] Project root not found. Place this batch file inside AI_Schedule_Agent. 1>&2
  goto finish
)
set "PROJECT=%PARENT%"
goto find_project

:project_found
set "PYTHON=%PROJECT%\.venv\Scripts\python.exe"
if not exist "%PYTHON%" (
  echo [ERROR] Project virtual environment Python not found: "%PYTHON%" 1>&2
  echo Create .venv in "%PROJECT%" using an installed Python executable and retry. 1>&2
  goto finish
)
pushd "%PROJECT%"
if errorlevel 1 (
  echo [ERROR] Cannot open project directory: "%PROJECT%" 1>&2
  goto finish
)
"%PYTHON%" -X utf8 -B "%PROJECT%\evaluation_pilot\pilot_compare.py" --local-only
set "EXIT_CODE=%ERRORLEVEL%"
popd

:finish
pause
exit /b %EXIT_CODE%

@echo off
setlocal
title AI Schedule Agent - 100-case Local Evaluation
set "EXIT_CODE=1"

pushd "%~dp0.."
if errorlevel 1 (
  echo [ERROR] Cannot open the project directory: "%~dp0.." 1>&2
  goto finish
)

set "PYTHON=%CD%\.venv\Scripts\python.exe"
set "SCRIPT=evaluation_pilot\evaluate_100.py"
set "RESULTS=%CD%\evaluation_pilot\results"
echo Test: 100-case local-only evaluation ^(Ollama qwen3:4b^)
echo Python: "%PYTHON%"
echo Results: "%RESULTS%\evaluation100_*.json"
echo.

if not exist "%PYTHON%" (
  echo [ERROR] Project virtual environment Python not found: "%PYTHON%" 1>&2
  goto restore_directory
)
if not exist "%SCRIPT%" (
  echo [ERROR] Evaluation script not found: "%CD%\%SCRIPT%" 1>&2
  goto restore_directory
)

set "TODO_AGENT_DB_PATH=:memory:"
"%PYTHON%" -X utf8 -B "%SCRIPT%" --local-only
set "EXIT_CODE=%ERRORLEVEL%"
if not "%EXIT_CODE%"=="0" (
  echo [ERROR] Evaluation process failed. See the output above. 1>&2
) else (
  echo See the PASS / FAIL / REVIEW summary above.
  echo Results directory: "%RESULTS%"
)

:restore_directory
popd
:finish
echo.
echo Exit code: %EXIT_CODE%
pause
exit /b %EXIT_CODE%

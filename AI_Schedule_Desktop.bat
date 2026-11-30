@echo off
setlocal DisableDelayedExpansion
if exist "%~dp0app.py" (set "PROJECT=%~dp0"& goto launch)
if exist "D:\GitHub\AI_Schedule_Agent\app.py" (set "PROJECT=D:\GitHub\AI_Schedule_Agent"& goto launch)
if exist "%USERPROFILE%\AI_Schedule_Agent\app.py" (set "PROJECT=%USERPROFILE%\AI_Schedule_Agent"& goto launch)
echo Select the AI_Schedule_Agent folder containing app.py.
for /f "delims=" %%D in ('powershell -NoProfile -STA -Command "Add-Type -AssemblyName System.Windows.Forms; $d=New-Object System.Windows.Forms.FolderBrowserDialog; if ($d.ShowDialog() -eq 'OK') { $d.SelectedPath }"') do set "PROJECT=%%D"
if not defined PROJECT exit /b 1
:launch
pushd "%PROJECT%" || goto fail
if not exist app.py goto fail
echo Project: "%CD%"
if exist ".venv\Scripts\python.exe" (set "PY=.venv\Scripts\python.exe"& goto run)
if exist "venv\Scripts\python.exe" (set "PY=venv\Scripts\python.exe"& goto run)
if exist "%USERPROFILE%\.venv\Scripts\python.exe" (set "PY=%USERPROFILE%\.venv\Scripts\python.exe"& goto run)
where py >nul 2>&1
if errorlevel 1 goto python
py -3 -m streamlit run app.py --server.address 127.0.0.1 --server.port 8505 --server.headless false
goto done
:python
set "PY=python"
:run
"%PY%" -m streamlit run app.py --server.address 127.0.0.1 --server.port 8505 --server.headless false
:done
if errorlevel 1 goto fail
exit /b 0
:fail
echo Could not start the app. Check the project folder and the error above.
pause
exit /b 1

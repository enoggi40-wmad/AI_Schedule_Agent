@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0" || exit /b 1
rem Scores the chat agent on evaluation_pilot\measure_sentences.csv using a throwaway database.
rem Your real schedule (data\todo.db) is not touched. Ollama must be running.
set "PY=python"
if exist "%USERPROFILE%\.venv\Scripts\python.exe" set "PY=%USERPROFILE%\.venv\Scripts\python.exe"
if exist "%~dp0.venv\Scripts\python.exe" set "PY=%~dp0.venv\Scripts\python.exe"
set "PYTHONIOENCODING=utf-8"
"%PY%" evaluation_pilot\measure.py %*
pause

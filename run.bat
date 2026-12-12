@echo off
REM Run AITs Serial Studio from source (development)
REM Author: Hengchen Tian (ilubimu)
cd /d "%~dp0"

if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" main.py %*
) else (
    python main.py %*
)

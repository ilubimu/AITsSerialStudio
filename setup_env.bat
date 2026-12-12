@echo off
REM ===========================================================================
REM  AITs Serial Studio - prepare local build environment
REM  Author: Hengchen Tian (ilubimu)
REM
REM  Creates .venv and installs PySide6 / PyInstaller / Pillow.
REM  Run this once, then use build_exe.bat.
REM ===========================================================================
setlocal EnableExtensions
cd /d "%~dp0"

set "PYTHON=python"
"%PYTHON%" -c "import sys" >nul 2>nul
if errorlevel 1 (
    echo [ERROR] No usable Python found. Install 64-bit Python 3.10-3.12 and add it to PATH.
    exit /b 1
)

"%PYTHON%" -c "import sys; raise SystemExit(0 if (3, 10) <= sys.version_info[:2] < (3, 13) else 1)"
if errorlevel 1 (
    echo [ERROR] Python 3.10-3.12 is required ^(3.11 recommended^).
    "%PYTHON%" --version
    exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
    echo === Creating virtual environment .venv ...
    "%PYTHON%" -m venv .venv
    if errorlevel 1 (
        echo [ERROR] Failed to create .venv
        exit /b 1
    )
)

echo === Installing build dependencies ...
".venv\Scripts\python.exe" -m pip install --upgrade pip
if errorlevel 1 goto fail
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto fail

echo.
echo Environment ready: %CD%\.venv
echo Run build_exe.bat to produce dist\AITsSerialStudio.exe
endlocal
exit /b 0

:fail
echo.
echo [ERROR] Environment setup failed. Check the network and Python version.
exit /b 1

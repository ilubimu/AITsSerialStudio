@echo off
REM ===========================================================================
REM  AITs Serial Studio - build a single-file Windows executable
REM  Author: Hengchen Tian (ilubimu)
REM
REM  Requires: Python 3.10-3.12 (64-bit, 3.11 recommended)
REM  First run: setup_env.bat
REM  Output:    dist\AITsSerialStudio.exe
REM ===========================================================================
setlocal EnableExtensions
cd /d "%~dp0"

set "ROOT=%CD%"
set "PYTHON=python"
if exist ".venv\Scripts\python.exe" set "PYTHON=%ROOT%\.venv\Scripts\python.exe"

"%PYTHON%" -c "import sys" >nul 2>nul
if errorlevel 1 (
    echo [ERROR] No usable Python found. Install 64-bit Python 3.10+ or run setup_env.bat.
    exit /b 1
)

"%PYTHON%" -c "import sys; raise SystemExit(0 if (3, 10) <= sys.version_info[:2] < (3, 13) else 1)"
if errorlevel 1 (
    echo [ERROR] Python 3.10-3.12 is required (3.11 recommended^).
    "%PYTHON%" --version
    exit /b 1
)

"%PYTHON%" -c "import PySide6, PyInstaller" >nul 2>nul
if errorlevel 1 (
    echo [ERROR] Missing build dependencies. Run setup_env.bat first:
    echo         setup_env.bat
    exit /b 1
)

if not exist "assets\app.ico" (
    echo === Generating application icon ...
    "%PYTHON%" tools\make_icon.py
    if errorlevel 1 goto fail_deps
)
if not exist "assets\arrow-down-dark.png" (
    echo === Generating UI arrow assets ...
    "%PYTHON%" tools\make_ui_assets.py
    if errorlevel 1 goto fail_deps
)

set "ICON=%ROOT%\assets\app.ico"
set "ASSETS=%ROOT%\assets"
echo === Python: %PYTHON%
echo === Building single-file exe -^> dist\AITsSerialStudio.exe ...

"%PYTHON%" -m PyInstaller --noconfirm --clean --windowed --onefile ^
 --name AITsSerialStudio ^
 --icon "%ICON%" ^
 --add-data "%ASSETS%;assets" ^
 --distpath dist --workpath build --specpath build ^
 --exclude-module PySide6.QtWebEngineCore ^
 --exclude-module PySide6.QtWebEngineWidgets ^
 --exclude-module PySide6.QtWebChannel ^
 --exclude-module PySide6.QtQml ^
 --exclude-module PySide6.QtQuick ^
 --exclude-module PySide6.QtQuick3D ^
 --exclude-module PySide6.QtMultimedia ^
 --exclude-module PySide6.QtMultimediaWidgets ^
 --exclude-module PySide6.QtPdf ^
 --exclude-module PySide6.QtPdfWidgets ^
 --exclude-module PySide6.QtCharts ^
 --exclude-module PySide6.QtDataVisualization ^
 --exclude-module PySide6.Qt3DCore ^
 --exclude-module PySide6.Qt3DRender ^
 --exclude-module PySide6.QtTest ^
 --exclude-module PySide6.QtSql ^
 --exclude-module PySide6.QtDesigner ^
 --exclude-module PySide6.QtHelp ^
 main.py
if errorlevel 1 goto fail

set "OUT=%ROOT%\dist\AITsSerialStudio.exe"
if not exist "%OUT%" (
    echo [ERROR] Build output missing: %OUT%
    goto fail
)

echo.
echo Build OK: %OUT%
echo dist\ and build\ are ignored by git; no zip is produced.
endlocal
exit /b 0

:fail_deps
echo [ERROR] Asset generation failed. Install Pillow:
echo         "%PYTHON%" -m pip install Pillow
exit /b 1

:fail
echo.
echo [ERROR] Build failed.
endlocal
exit /b 1

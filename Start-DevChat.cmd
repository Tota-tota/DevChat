@echo off
setlocal
cd /d "%~dp0"
python -c "import sys; sys.exit(sys.version_info < (3, 12))" >nul 2>&1
if not errorlevel 1 (
    python -B app.py
    if errorlevel 1 pause
    exit /b
)
py -3.12 -c "import sys" >nul 2>&1
if not errorlevel 1 (
    py -3.12 -B app.py
    if errorlevel 1 pause
    exit /b
)
echo Install Python 3.12 or newer from https://www.python.org/downloads/windows/ and run this file again.
pause

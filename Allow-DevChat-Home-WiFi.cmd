@echo off
setlocal
cd /d "%~dp0"
powershell.exe -NoProfile -File "%~dp0Allow-DevChat-Home-WiFi.ps1"
pause

@echo off
title XeroxFlow - WhatsApp QR Bridge (Linked Devices)
setlocal

set ROOT=%~dp0..
cd /d "%ROOT%\wa_bridge"

echo ==============================================================
echo   XeroxFlow WhatsApp QR Bridge (Uses Your Existing WhatsApp!)
echo   Keep XeroxFlow Backend running (scripts\start_xeroxflow.bat)
echo ==============================================================

if not exist "node_modules" (
  echo Installing WhatsApp bridge packages (first time only)...
  call npm.cmd install --no-audit --no-fund
)

echo Starting QR Bridge...
node bridge.js
pause
endlocal

@echo off
title XeroxFlow + WhatsApp QR Bridge Launcher
setlocal

set ROOT=%~dp0..
cd /d "%ROOT%"

echo ==============================================================
echo   Starting XeroxFlow Dashboard + WhatsApp QR Bridge...
echo   Dashboard: http://127.0.0.1:8765 (admin / xerox123)
echo   Number:    +91 88490 19419
echo ==============================================================

if not exist "backend\data\samples\rahul_college_notes.pdf" (
  python scripts\generate_samples.py
)

start "XeroxFlow Backend" /MIN cmd /c "cd /d "%ROOT%\backend" && python -m uvicorn app.main:app --host 127.0.0.1 --port 8765"

echo Waiting for XeroxFlow backend to initialize...
timeout /t 3 /nobreak > nul

start "" "http://127.0.0.1:8765"

start "XeroxFlow WhatsApp QR Bridge" cmd /k "cd /d "%ROOT%\wa_bridge" && node bridge.js"

echo Both XeroxFlow and the WhatsApp QR Bridge are starting!
echo Scan the QR code inside the "XeroxFlow WhatsApp QR Bridge" window
echo using WhatsApp on +91 88490 19419 (Linked Devices -^> Link a device).
endlocal

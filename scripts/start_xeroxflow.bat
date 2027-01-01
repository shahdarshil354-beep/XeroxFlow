@echo off
title XeroxFlow - Smart WhatsApp-to-Print Automation
setlocal

set ROOT=%~dp0..
cd /d "%ROOT%"

echo ========================================================
echo   Starting XeroxFlow Print Automation Server...
echo   Dashboard: http://127.0.0.1:8765
echo   Default Login: admin / xerox123
echo ========================================================

if not exist "backend\data\samples\rahul_college_notes.pdf" (
  echo Generating sample PDFs for simulation mode...
  python scripts\generate_samples.py
)

start "XeroxFlow Backend" /MIN cmd /c "cd /d "%ROOT%\backend" && python -m uvicorn app.main:app --host 127.0.0.1 --port 8765"

timeout /t 2 /nobreak > nul
start "" "http://127.0.0.1:8765"

echo XeroxFlow is running! Close the minimized backend window to stop.
endlocal

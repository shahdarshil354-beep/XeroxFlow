@echo off
title Stop XeroxFlow
setlocal

echo Stopping XeroxFlow processes...

taskkill /FI "WINDOWTITLE eq XeroxFlow Backend*" /T /F > nul 2>&1
taskkill /FI "WINDOWTITLE eq XeroxFlow WhatsApp QR Bridge*" /T /F > nul 2>&1
taskkill /FI "WINDOWTITLE eq XeroxFlow - WhatsApp QR Bridge*" /T /F > nul 2>&1
taskkill /FI "WINDOWTITLE eq XeroxFlow Central WhatsApp Relay Hub*" /T /F > nul 2>&1

echo.
echo All XeroxFlow windows and background services have been stopped!
echo (Your WhatsApp link session in wa_bridge\auth_info is safely saved.)
echo.
pause
endlocal

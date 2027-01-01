@echo off
setlocal
title Uninstall XeroxFlow

echo Stopping XeroxFlow if running...
taskkill /F /IM XeroxFlow.exe >nul 2>&1

echo Removing shortcuts and program files...
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "Remove-Item -Force -ErrorAction SilentlyContinue ([Environment]::GetFolderPath('Desktop') + '\XeroxFlow.lnk'); " ^
  "Remove-Item -Force -ErrorAction SilentlyContinue ([Environment]::GetFolderPath('Programs') + '\XeroxFlow.lnk');"

if exist "%LOCALAPPDATA%\Programs\XeroxFlow" rmdir /S /Q "%LOCALAPPDATA%\Programs\XeroxFlow"

echo.
echo XeroxFlow has been uninstalled.
echo Your shop data (database & receipts) was kept safely in:
echo   %LOCALAPPDATA%\XeroxFlow\data
echo.
pause
endlocal

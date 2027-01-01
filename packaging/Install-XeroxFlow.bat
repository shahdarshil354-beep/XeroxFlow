@echo off
setlocal
title XeroxFlow Shop Installer

set "SRC=%~dp0XeroxFlow.exe"
set "DEST_DIR=%LOCALAPPDATA%\Programs\XeroxFlow"
set "DEST=%DEST_DIR%\XeroxFlow.exe"

if not exist "%SRC%" (
    echo [ERROR] XeroxFlow.exe not found next to this installer!
    pause
    exit /b 1
)

echo ==================================================
echo   Installing XeroxFlow for your Photocopy Shop...
echo ==================================================
echo.

if not exist "%DEST_DIR%" mkdir "%DEST_DIR%"
copy /Y "%SRC%" "%DEST%" >nul
if errorlevel 1 (
    echo [ERROR] Could not copy XeroxFlow.exe. Close XeroxFlow if it is running and retry.
    pause
    exit /b 1
)

echo Creating Desktop and Start Menu shortcuts...
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$ws = New-Object -ComObject WScript.Shell; " ^
  "$desk = [Environment]::GetFolderPath('Desktop') + '\XeroxFlow.lnk'; " ^
  "$s1 = $ws.CreateShortcut($desk); $s1.TargetPath = '%DEST%'; $s1.WorkingDirectory = '%DEST_DIR%'; $s1.IconLocation = '%DEST%,0'; $s1.Description = 'XeroxFlow WhatsApp-to-Print Shop Automation'; $s1.Save(); " ^
  "$sm = [Environment]::GetFolderPath('Programs') + '\XeroxFlow.lnk'; " ^
  "$s2 = $ws.CreateShortcut($sm); $s2.TargetPath = '%DEST%'; $s2.WorkingDirectory = '%DEST_DIR%'; $s2.IconLocation = '%DEST%,0'; $s2.Description = 'XeroxFlow WhatsApp-to-Print Shop Automation'; $s2.Save();"

echo.
echo ==================================================
echo   Installation Complete!
echo   - Shortcut added to Desktop and Start Menu
echo   - Shop Data folder: %LOCALAPPDATA%\XeroxFlow\data
echo   - Default Login: admin / xerox123
echo     (Please change your password in Settings!)
echo ==================================================
echo.
set /p "LAUNCH=Launch XeroxFlow now? (Y/N): "
if /I "%LAUNCH%"=="Y" start "" "%DEST%"
if /I "%LAUNCH%"=="" start "" "%DEST%"
endlocal

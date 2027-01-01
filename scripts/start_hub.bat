@echo off
title XeroxFlow Central WhatsApp Relay Hub
setlocal

set ROOT=%~dp0..
cd /d "%ROOT%\hub"

set XF_HUB_WHATSAPP_NUMBER=918849019419

echo ==============================================================
echo   XeroxFlow Central Managed WhatsApp Relay Hub (Multi-Shop)
echo   Hub URL:         http://127.0.0.1:8766
echo   Shop WhatsApp:   +91 88490 19419
echo   Demo Shop Code:  SHOP101
echo   Demo Shop Key:   xf-demo-key-shop101
echo   Admin Key:       xf-hub-admin-dev-key (override in env)
echo ==============================================================

python -m uvicorn app.main:app --host 0.0.0.0 --port 8766
endlocal

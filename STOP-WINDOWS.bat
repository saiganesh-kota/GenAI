@echo off
cd /d "%~dp0"
taskkill /IM cloudflared.exe /F >nul 2>&1
docker compose down
echo.
pause

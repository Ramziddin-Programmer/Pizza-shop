@echo off
rem PizzaShop: sayt, Cloudflare tunnel, Telegram bot va Kuryer botni to'xtatish.
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\stop_all.ps1"
echo.
pause

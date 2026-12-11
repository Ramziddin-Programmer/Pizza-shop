@echo off
rem PizzaShop: Cloudflare tunnel + Django sayt + Telegram bot (mijozlar) + Kuryer bot - bitta bosishda.
rem 4-oyna: python manage.py runcourierbot (.env dagi TELEGRAM_COURIER_BOT_TOKEN to'ldirilgan bo'lsa).
rem Asosiy ish tools\start_all.ps1 da.
chcp 65001 >nul
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\start_all.ps1"
echo.
pause

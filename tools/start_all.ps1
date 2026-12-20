# PizzaShop: Cloudflare tunnel + Django + Telegram botni bitta bosishda ishga tushirish.
# start_all.bat shu faylni chaqiradi. (Fayl ataylab faqat ASCII: Windows PowerShell 5.1 uchun.)
#
#  1) cloudflared tunnel  -> yangi https://....trycloudflare.com havolasini aniqlaydi
#  2) .env dagi WEBAPP_URL va SITE_URL ni shu havolaga almashtiradi (.env.bak - zaxira)
#  3) python manage.py runserver   (yangi .env bilan; sayt ommaviy - DOIM DEBUG=False, .env dagi qiymatdan qat'i nazar)
#  4) python -m bot                (mijoz boti: menyu tugmasini yangi havolaga o'zi o'rnatadi)
#  5) python manage.py runcourierbot (alohida KURYER boti - TELEGRAM_COURIER_BOT_TOKEN bo'lsa)
#  6) python manage.py run_scheduler (fon vazifalari: kuryer taqsimlash, to'lanmaganlarni bekor qilish, tozalash)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

$Port = 8000
$MetricsAddr = "127.0.0.1:47123"
$LogFile = Join-Path $env:TEMP "pizzashop-cloudflared.log"
$EnvFile = Join-Path $Root ".env"
$Activate = Join-Path $Root ".venv\Scripts\activate.bat"

function Write-Step($text) { Write-Host ""; Write-Host ">> $text" -ForegroundColor Cyan }
function Stop-WithError($text) { Write-Host ""; Write-Host "XATO: $text" -ForegroundColor Red; exit 1 }

function Test-Port($port) {
    $client = New-Object System.Net.Sockets.TcpClient
    try { $client.Connect("127.0.0.1", $port); return $true } catch { return $false } finally { $client.Close() }
}

function Start-Window($title, $command) {
    # Yangi cmd oynasi: .venv yoqiladi, keyin buyruq. Oyna yopilsa - jarayon ham to'xtaydi.
    $inner = "title $title & cd /d `"$Root`" & call `"$Activate`" && $command"
    Start-Process -FilePath "cmd.exe" -ArgumentList "/k `"$inner`"" -WorkingDirectory $Root | Out-Null
}

Write-Host "==============================================" -ForegroundColor DarkYellow
Write-Host "   PizzaShop - hammasini ishga tushirish" -ForegroundColor Yellow
Write-Host "==============================================" -ForegroundColor DarkYellow

# ---------- 0. Tekshiruvlar ----------
if (-not (Test-Path $Activate)) { Stop-WithError ".venv topilmadi ($Activate). Avval: python -m venv .venv va pip install -r requirements.txt" }
if (-not (Test-Path $EnvFile)) { Stop-WithError ".env fayli topilmadi." }

$Cloudflared = (Get-Command cloudflared -ErrorAction SilentlyContinue).Source
if (-not $Cloudflared) {
    foreach ($p in @("${env:ProgramFiles(x86)}\cloudflared\cloudflared.exe", "$env:ProgramFiles\cloudflared\cloudflared.exe", "$Root\cloudflared.exe")) {
        if (Test-Path $p) { $Cloudflared = $p; break }
    }
}
if (-not $Cloudflared) { Stop-WithError "cloudflared topilmadi. O'rnatish: winget install --id Cloudflare.cloudflared" }

# ---------- 1. Eski jarayonlar (ikkita bot bir vaqtda ishlasa Telegram 'Conflict' xatosi beradi) ----------
$old = @(Get-CimInstance Win32_Process | Where-Object {
    $_.CommandLine -and (
        ($_.Name -like "cloudflared*" -and $_.CommandLine -match "tunnel") -or
        ($_.Name -eq "cmd.exe" -and $_.CommandLine -match "title PizzaShop [0-9]") -or
        ($_.Name -like "python*" -and ($_.CommandLine -match "manage\.py\s+runserver" -or $_.CommandLine -match "-m\s+bot(\s|$)" -or $_.CommandLine -match "manage\.py\s+runcourierbot" -or $_.CommandLine -match "manage\.py\s+run_scheduler"))
    )
})
if ($old.Count -gt 0) {
    Write-Step "Avvaldan ishlab turgan jarayonlar topildi:"
    $old | ForEach-Object { Write-Host ("   PID {0,-6} {1}" -f $_.ProcessId, $_.CommandLine) -ForegroundColor DarkGray }
    $answer = Read-Host "   Ularni to'xtatib, yangidan ishga tushiraymi? [H/y] (Enter = Ha)"
    if ($answer -eq "" -or $answer -match "^[HhYy]") {
        $old | ForEach-Object { try { Stop-Process -Id $_.ProcessId -Force -ErrorAction Stop } catch {} }
        Start-Sleep -Seconds 2
        Write-Host "   To'xtatildi." -ForegroundColor Green
    }
}
if (Test-Port $Port) { Stop-WithError "$Port-port band (boshqa dastur ishlatyapti). Uni yoping va qayta urinib ko'ring." }

# ---------- 1b. Baza migratsiyalari (yangi model maydonlari bazaga qo'shiladi) ----------
Write-Step "Baza migratsiyalari tekshirilmoqda (manage.py migrate)..."
$Python = Join-Path $Root ".venv\Scripts\python.exe"
& $Python manage.py migrate --noinput
if ($LASTEXITCODE -ne 0) { Stop-WithError "migrate xato bilan tugadi - yuqoridagi xabarni o'qing." }
Write-Host "   Baza yangi." -ForegroundColor Green

# ---------- 2. 1-oyna: Cloudflare tunnel ----------
Write-Step "1/3  Cloudflare tunnel ishga tushmoqda..."
Remove-Item $LogFile -ErrorAction SilentlyContinue
Start-Window "PizzaShop 1 - Cloudflare tunnel" "`"$Cloudflared`" tunnel --url http://127.0.0.1:$Port --metrics $MetricsAddr --logfile `"$LogFile`""

$Url = $null
$deadline = (Get-Date).AddSeconds(60)
while (-not $Url -and (Get-Date) -lt $deadline) {
    Start-Sleep -Seconds 1
    Write-Host "." -NoNewline
    try {   # cloudflared'ning o'z API'si: {"hostname":"xxx.trycloudflare.com"}
        $info = Invoke-RestMethod -Uri "http://$MetricsAddr/quicktunnel" -TimeoutSec 2
        if ($info.hostname) { $Url = "https://$($info.hostname)" }
    } catch {}
    if (-not $Url -and (Test-Path $LogFile)) {   # zaxira yo'l: log fayldan qidirish
        $m = Select-String -Path $LogFile -Pattern "https://[a-z0-9-]+\.trycloudflare\.com" -ErrorAction SilentlyContinue | Select-Object -Last 1
        if ($m) { $Url = $m.Matches[0].Value }
    }
}
Write-Host ""

# ---------- 3. .env ni yangilash ----------
if ($Url) {
    Write-Step "2/3  .env yangilanmoqda: WEBAPP_URL va SITE_URL = $Url"
    Copy-Item $EnvFile "$EnvFile.bak" -Force
    $text = [IO.File]::ReadAllText($EnvFile)
    foreach ($key in @("WEBAPP_URL", "SITE_URL")) {
        $pattern = "(?m)^[ \t]*$key[ \t]*=.*?(\r?)$"
        if ([regex]::IsMatch($text, $pattern)) {
            $text = [regex]::Replace($text, $pattern, { param($m) "$key=$Url" + $m.Groups[1].Value })
        } else {
            if ($text.Length -gt 0 -and -not $text.EndsWith("`n")) { $text += "`r`n" }
            $text += "$key=$Url`r`n"
        }
    }
    [IO.File]::WriteAllText($EnvFile, $text, (New-Object System.Text.UTF8Encoding($false)))
    Write-Host "   Saqlandi (eski nusxa: .env.bak)" -ForegroundColor Green
} else {
    Write-Host ""
    Write-Host "DIQQAT: Cloudflare havolasi 60 soniyada aniqlanmadi." -ForegroundColor Red
    Write-Host "  '1 - Cloudflare tunnel' oynasidagi https://....trycloudflare.com havolani" -ForegroundColor Yellow
    Write-Host "  .env dagi WEBAPP_URL va SITE_URL ga qo'lda yozing, keyin Django va bot oynalarini qayta oching." -ForegroundColor Yellow
}

# ---------- 4. 2-oyna: Django ----------
# Tunnel orqali sayt butun internetga ochiq: DEBUG doim o'chiq (aks holda xato sahifalarida URL ro'yxati, sozlamalar
# va kod ko'rinadi). Jarayon muhitidagi qiymat .env dagidan ustun (load_dotenv uni almashtirmaydi).
#   SERVE_MEDIA=True        - bitta kompyuterda nginx/Caddy yo'q: /media/ ni Django beradi (serverda - Caddy, deploy/)
#   CLIENT_IP_HEADER        - Cloudflare mijozning haqiqiy IP sini shu sarlavhada beradi (login bloklash IP bo'yicha)
#   DJANGO_ALLOWED_HOSTS    - faqat lokal + tunnel domeni (WEBAPP_URL dan avtomatik qo'shiladi), "*" emas
$ProdEnv = "set DJANGO_DEBUG=False&& set DJANGO_ALLOWED_HOSTS=127.0.0.1,localhost&& set SERVE_MEDIA=True&& set CLIENT_IP_HEADER=HTTP_CF_CONNECTING_IP&&"

Write-Step "Statik fayllar yig'ilmoqda (collectstatic - DEBUG=False da ularni WhiteNoise beradi)..."
& $Python manage.py collectstatic --noinput -v 0
if ($LASTEXITCODE -ne 0) { Stop-WithError "collectstatic xato bilan tugadi - yuqoridagi xabarni o'qing." }
Write-Host "   Tayyor." -ForegroundColor Green

Write-Step "3/3  Django server va Telegram bot ishga tushmoqda..."
Start-Window "PizzaShop 2 - Django server" "$ProdEnv python manage.py runserver 127.0.0.1:$Port --noreload"

$deadline = (Get-Date).AddSeconds(60)
while (-not (Test-Port $Port) -and (Get-Date) -lt $deadline) { Start-Sleep -Milliseconds 700 }
if (Test-Port $Port) { Write-Host "   Django tayyor: http://127.0.0.1:$Port" -ForegroundColor Green }
else { Write-Host "   Django hali javob bermayapti - '2 - Django server' oynasidagi xatoni ko'ring." -ForegroundColor Red }

# ---------- 5. 3-oyna: Telegram bot (mijozlar) ----------
Start-Window "PizzaShop 3 - Telegram bot" "python -m bot"

# ---------- 5b. 4-oyna: Kuryer Telegram boti ----------
if ([IO.File]::ReadAllText($EnvFile) -match "(?m)^[ 	]*TELEGRAM_COURIER_BOT_TOKEN[ 	]*=[ 	]*\S+") {
    Start-Window "PizzaShop 4 - Kuryer bot" "python manage.py runcourierbot"
    Write-Host "   Kuryer boti ishga tushdi (4-oyna)." -ForegroundColor Green
} else {
    Write-Host "   Kuryer boti o'tkazib yuborildi: .env dagi TELEGRAM_COURIER_BOT_TOKEN bo'sh." -ForegroundColor Yellow
}

# ---------- 5c. 5-oyna: Fon vazifalari (scheduler) ----------
Start-Window "PizzaShop 5 - Scheduler" "python manage.py run_scheduler"
Write-Host "   Fon vazifalari ishga tushdi (5-oyna): kuryer taqsimlash, to'lanmaganlarni bekor qilish." -ForegroundColor Green

# ---------- 6. Natija ----------
$ok = $false
if ($Url) {
    Write-Host "   Internet havola tekshirilmoqda (Cloudflare DNS - 1 daqiqagacha)..." -ForegroundColor DarkGray
    for ($i = 0; $i -lt 30 -and -not $ok; $i++) {
        try { $r = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 5 -MaximumRedirection 5; $ok = $r.StatusCode -lt 500 } catch { Write-Host "." -NoNewline; Start-Sleep -Seconds 3 }
    }
    try { Set-Clipboard -Value $Url } catch {}
}

# Havolalar faylga ham yoziladi: SAYT_LINKI.txt (loyiha papkasida)
$LinksFile = Join-Path $Root "SAYT_LINKI.txt"
$linkLines = @(
    "PizzaShop havolalari - $(Get-Date -Format 'yyyy-MM-dd HH:mm')",
    "",
    "Sayt (mijozlar):            $Url",
    "Xodimlar kirishi:           $Url/staff/login/",
    "Bir martalik parolni almashtirish: $Url/auth/password/change/",
    "Telegram Web App:           $Url/webapp/",
    "Lokal (shu kompyuter):      http://127.0.0.1:$Port",
    "",
    "Diqqat: start_all.bat qayta ishga tushirilganda havola o'zgaradi."
)
if ($Url) { [IO.File]::WriteAllLines($LinksFile, $linkLines, (New-Object System.Text.UTF8Encoding($false))) }

Write-Host ""
Write-Host "==============================================================" -ForegroundColor DarkYellow
if ($Url) {
    Write-Host "  SAYT (internet):  $Url" -ForegroundColor Green
    Write-Host "  Xodimlar kirishi: $Url/staff/login/" -ForegroundColor Green
    Write-Host "  Bir martalik parolni almashtirish: $Url/auth/password/change/" -ForegroundColor Green
    Write-Host "  Telegram Web App: $Url/webapp/" -ForegroundColor Green
    Write-Host "  (havolalar SAYT_LINKI.txt fayliga ham yozildi)" -ForegroundColor DarkGray
    Write-Host "  (havola buferga nusxalandi - Ctrl+V bilan qo'yish mumkin)" -ForegroundColor DarkGray
    if (-not $ok) { Write-Host "  Havola hali ochilmadi - Cloudflare DNS 1-2 daqiqada tayyor bo'ladi." -ForegroundColor Yellow }
}
Write-Host "  Lokal:            http://127.0.0.1:$Port" -ForegroundColor Green
Write-Host ""
Write-Host "  Bot ishga tushganda menyu tugmasini yangi havolaga O'ZI o'rnatadi." -ForegroundColor White
Write-Host "  Faqat @BotFather da Mini App (/myapps yoki 'Main App') manzilini" -ForegroundColor White
Write-Host "  qo'lda kiritgan bo'lsangiz - u yerda ham yangi havolani yozing." -ForegroundColor White
Write-Host ""
# Google bilan kirish yoqilgan bo'lsa - yangi havolani Google Console'ga qo'shish kerak
if ($Url -and ([IO.File]::ReadAllText($EnvFile) -match "(?m)^GOOGLE_CLIENT_ID=\S+")) {
    Write-Host "  GOOGLE: console.cloud.google.com -> Credentials -> OAuth client ->" -ForegroundColor Yellow
    Write-Host "  'Authorized JavaScript origins' ga qo'shing: $Url" -ForegroundColor Yellow
    Write-Host ""
}
Write-Host "  To'xtatish: toxtatish.bat ni bosing (yoki 4 ta oynani yoping)." -ForegroundColor DarkGray
Write-Host "==============================================================" -ForegroundColor DarkYellow

# Saytni brauzerda ochish
if ($Url -and $ok) { Start-Process $Url } elseif (Test-Port $Port) { Start-Process "http://127.0.0.1:$Port" }

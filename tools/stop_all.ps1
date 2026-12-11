# PizzaShop: tunnel, Django server va Telegram botni to'xtatish. toxtatish.bat shu faylni chaqiradi. (Faqat ASCII.)
$procs = @(Get-CimInstance Win32_Process | Where-Object {
    $_.CommandLine -and (
        ($_.Name -like "cloudflared*" -and $_.CommandLine -match "tunnel") -or
        ($_.Name -eq "cmd.exe" -and $_.CommandLine -match "title PizzaShop [0-9]") -or
        ($_.Name -like "python*" -and ($_.CommandLine -match "manage\.py\s+runserver" -or $_.CommandLine -match "-m\s+bot(\s|$)" -or $_.CommandLine -match "manage\.py\s+runcourierbot" -or $_.CommandLine -match "manage\.py\s+run_scheduler"))
    )
})
if ($procs.Count -eq 0) {
    Write-Host "Hech narsa ishlamayapti - to'xtatadigan jarayon yo'q." -ForegroundColor Yellow
    exit 0
}
foreach ($p in $procs) {
    try { Stop-Process -Id $p.ProcessId -Force -ErrorAction Stop; Write-Host ("  To'xtatildi: PID {0}  {1}" -f $p.ProcessId, $p.CommandLine) -ForegroundColor DarkGray } catch {}
}
Write-Host ""
Write-Host "Tayyor: sayt, tunnel va bot to'xtatildi." -ForegroundColor Green

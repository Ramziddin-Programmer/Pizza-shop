#!/bin/sh
# PizzaShop — bazaning kunlik zaxirasi: lokal (./backups) + shifrlangan nusxa Backblaze B2 ga (server tashqarisida).
#
# Har kuni:   pg_dump → backups/pizzashop-<vaqt>.dump (lokal, 14 kun)
#             → age bilan shifrlash (faqat ochiq kalit serverda; yopiq kalit — faqat egasida)
#             → B2: daily/<nom>.dump.age  (oyning 1-kuni qo'shimcha monthly/ ga ham)
#             Eskilarini B2 ning o'zi o'chiradi (Lifecycle Rules): serverdagi kalitda o'chirish huquqi YO'Q.
# Haftada 1 marta (yakshanba): lokal zaxira vaqtinchalik bazaga tiklab ko'riladi (jadval va qatorlar soni)
#             va B2 dagi oxirgi fayl o'qish kaliti bilan yuklab olinib, yuborilgani bilan solishtiriladi (sha256).
# Xato bo'lsa — Telegram'ga xabar (TELEGRAM_BOT_TOKEN, TELEGRAM_ALERT_CHAT_ID). Haftalik tekshiruv natijasi ham.
#
# Batafsil: deploy/backup/README.md
set -u

DB_HOST=${DB_HOST:-db}
DB_USER=${DB_USER:-pizzashop}
DB_NAME=${DB_NAME:-pizzashop}
DIR=${BACKUP_DIR:-/backups}
LOCAL_DAYS=${BACKUP_LOCAL_DAYS:-14}
HEARTBEAT=/tmp/backup-heartbeat

log() { echo "[$(date '+%Y-%m-%d %H:%M:%S')] $*"; }

notify() {
    log "TELEGRAM: $1"
    [ -n "${TELEGRAM_BOT_TOKEN:-}" ] && [ -n "${TELEGRAM_ALERT_CHAT_ID:-}" ] || return 0
    curl -fsS -m 20 "https://api.telegram.org/bot${TELEGRAM_BOT_TOKEN}/sendMessage" \
        --data-urlencode "chat_id=${TELEGRAM_ALERT_CHAT_ID}" \
        --data-urlencode "text=🗄 PizzaShop zaxira: $1" >/dev/null || log "Telegram'ga yuborilmadi"
}

fail() { log "XATO: $1"; notify "❌ $1"; return 1; }

offsite_enabled() { [ -n "${B2_WRITE_KEY_ID:-}" ] && [ -n "${B2_WRITE_KEY:-}" ] && [ -n "${B2_BUCKET:-}" ]; }

# rclone sozlamasi faqat muhit o'zgaruvchilari orqali (diskka kalit yozilmaydi). S3 API: oddiy PUT/GET,
# bucket ro'yxati va mavjudligini tekshirish kerak emas (kalitda bunday huquq yo'q).
rclone_as() { # $1 = KEY_ID, $2 = KEY, qolganlari — rclone argumentlari
    id=$1; key=$2; shift 2
    RCLONE_CONFIG_B2_TYPE=s3 RCLONE_CONFIG_B2_PROVIDER=Other \
    RCLONE_CONFIG_B2_ENDPOINT="https://${B2_ENDPOINT}" RCLONE_CONFIG_B2_REGION="${B2_REGION:-us-east-005}" \
    RCLONE_CONFIG_B2_ACCESS_KEY_ID="$id" RCLONE_CONFIG_B2_SECRET_ACCESS_KEY="$key" \
        rclone --s3-no-check-bucket --retries 5 --low-level-retries 10 --contimeout 30s --timeout 5m "$@"
}

daily_backup() {
    ts=$(date +%Y%m%d-%H%M)
    name="$DB_NAME-$ts.dump"
    log "pg_dump → $DIR/$name"
    pg_dump -h "$DB_HOST" -U "$DB_USER" -Fc "$DB_NAME" > "$DIR/$name.part" || { rm -f "$DIR/$name.part"; fail "pg_dump ishlamadi"; return 1; }
    mv "$DIR/$name.part" "$DIR/$name"
    find "$DIR" -maxdepth 1 -name "$DB_NAME-*.dump" -mtime +"$LOCAL_DAYS" -delete

    if ! offsite_enabled; then
        log "B2 sozlanmagan (B2_WRITE_KEY_ID / B2_WRITE_KEY / B2_BUCKET) — faqat lokal zaxira"
        return 0
    fi
    [ -n "${BACKUP_AGE_RECIPIENT:-}" ] || { fail "BACKUP_AGE_RECIPIENT (ochiq kalit) yo'q — shifrlanmagan zaxira tashqariga yuborilmaydi"; return 1; }

    enc="/tmp/$name.age"
    age -r "$BACKUP_AGE_RECIPIENT" -o "$enc" "$DIR/$name" || { rm -f "$enc"; fail "shifrlash (age) ishlamadi"; return 1; }
    sha=$(sha256sum "$enc" | cut -d' ' -f1)
    if ! rclone_as "$B2_WRITE_KEY_ID" "$B2_WRITE_KEY" copyto --no-check-dest "$enc" "b2:$B2_BUCKET/daily/$name.age"; then
        rm -f "$enc"; fail "B2 ga yuklanmadi (daily/$name.age)"; return 1
    fi
    if [ "$(date +%d)" = "01" ]; then
        rclone_as "$B2_WRITE_KEY_ID" "$B2_WRITE_KEY" copyto --no-check-dest "$enc" "b2:$B2_BUCKET/monthly/$name.age" \
            || fail "oylik nusxa B2 ga yuklanmadi"
    fi
    rm -f "$enc"
    echo "daily/$name.age $sha" > "$DIR/.last-offsite"
    log "B2: daily/$name.age ($(du -h "$DIR/$name" | cut -f1)) sha256=$sha"
}

weekly_check() {
    last=$(ls -1t "$DIR"/"$DB_NAME"-*.dump 2>/dev/null | head -n1)
    [ -n "$last" ] || { fail "tekshiruv: lokal zaxira topilmadi"; return 1; }
    check_db="${DB_NAME}_restore_check"
    log "Tiklash testi: $last → $check_db"
    dropdb -h "$DB_HOST" -U "$DB_USER" --if-exists "$check_db" && createdb -h "$DB_HOST" -U "$DB_USER" "$check_db" \
        || { fail "tiklash testi: vaqtinchalik baza yaratilmadi"; return 1; }
    if ! pg_restore -h "$DB_HOST" -U "$DB_USER" -d "$check_db" --no-owner --exit-on-error "$last" >/tmp/restore.log 2>&1; then
        tail -n 5 /tmp/restore.log
        dropdb -h "$DB_HOST" -U "$DB_USER" --if-exists "$check_db"
        fail "tiklash testi muvaffaqiyatsiz: $(basename "$last")"; return 1
    fi
    tables=$(psql -h "$DB_HOST" -U "$DB_USER" -d "$check_db" -Atc "select count(*) from information_schema.tables where table_schema='public'")
    orders=$(psql -h "$DB_HOST" -U "$DB_USER" -d "$check_db" -Atc "select count(*) from orders_order" 2>/dev/null || echo "?")
    users=$(psql -h "$DB_HOST" -U "$DB_USER" -d "$check_db" -Atc "select count(*) from accounts_user" 2>/dev/null || echo "?")
    dropdb -h "$DB_HOST" -U "$DB_USER" --if-exists "$check_db"
    [ "${tables:-0}" -gt 10 ] || { fail "tiklash testi: jadvallar juda kam ($tables)"; return 1; }
    report="✅ haftalik tekshiruv: tiklandi ($tables jadval, $orders buyurtma, $users foydalanuvchi)"

    if offsite_enabled && [ -n "${B2_READ_KEY_ID:-}" ] && [ -n "${B2_READ_KEY:-}" ] && [ -f "$DIR/.last-offsite" ]; then
        read -r path sha < "$DIR/.last-offsite"
        if rclone_as "$B2_READ_KEY_ID" "$B2_READ_KEY" copyto "b2:$B2_BUCKET/$path" /tmp/verify.age \
            && [ "$(sha256sum /tmp/verify.age | cut -d' ' -f1)" = "$sha" ]; then
            report="$report; B2 dagi oxirgi nusxa butun ($path)"
        else
            rm -f /tmp/verify.age; fail "B2 dagi $path yuklab olinmadi yoki buzilgan"; return 1
        fi
        rm -f /tmp/verify.age
    elif offsite_enabled; then
        report="$report; B2 o'qish kaliti (B2_READ_KEY_ID / B2_READ_KEY) yo'q — tashqi nusxa tekshirilmadi"
    fi
    notify "$report"
}

case "${1:-loop}" in
    once) daily_backup ;;
    check) weekly_check ;;
    loop)
        # Kuniga bir marta, BACKUP_HOUR da (server vaqti bo'yicha, standart 03:00 — buyurtmalar kam payt)
        hour=${BACKUP_HOUR:-3}
        log "Zaxira xizmati ishga tushdi (har kuni soat $hour:00; B2: $(offsite_enabled && echo yoqilgan || echo sozlanmagan))"
        touch "$HEARTBEAT"
        last_day=""
        while true; do
            touch "$HEARTBEAT"
            today=$(date +%Y%m%d)
            if [ "$(date +%H)" -eq "$hour" ] 2>/dev/null && [ "$today" != "$last_day" ]; then
                last_day=$today
                daily_backup && [ "$(date +%u)" = "7" ] && weekly_check
            fi
            sleep 300
        done
        ;;
    *) echo "foydalanish: backup.sh [loop|once|check]"; exit 2 ;;
esac

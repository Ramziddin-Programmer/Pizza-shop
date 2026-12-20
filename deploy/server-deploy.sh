#!/bin/sh
# PizzaShop — serverda avtomatik yangilash (GitHub Actions → SSH).
#
# Serverga o'rnatiladi: /usr/local/bin/pizzashop-deploy (root, 755). GitHub'dagi deploy kaliti
# ~/.ssh/authorized_keys da  restrict,command="/usr/local/bin/pizzashop-deploy"  bilan cheklangan:
# u kalit bilan serverda faqat SHU skript ishlaydi (shell, port forwarding va h.k. yo'q).
#
# Kirish (stdin): loyiha kodi — `git archive --format=tar.gz HEAD`.
# Qadamlar: kodni tekshirish → bazaning zaxira nusxasi → kodni almashtirish (.env, backups tegilmaydi)
#           → image qayta yig'ish va ishga tushirish (migrate avtomatik) → sayt tirikligini tekshirish.
# Sayt tirilmasa — oldingi image'ga qaytariladi va xato qaytadi (GitHub'da qizil).
set -eu

APP=/opt/pizzashop
COMPOSE="docker compose -f deploy/docker-compose.shared.yml --project-directory ."
TS=$(date +%Y%m%d-%H%M%S)

log() { echo "[$(date +%H:%M:%S)] $*"; }

# Bir vaqtda faqat bitta deploy
exec 9>/tmp/pizzashop-deploy.lock
flock -n 9 || { log "Boshqa deploy hali tugamagan — kuting."; exit 1; }

TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT

log "Kod qabul qilinmoqda..."
tar -xzf - -C "$TMP"
for f in manage.py Dockerfile deploy/docker-compose.shared.yml; do
    [ -f "$TMP/$f" ] || { log "XATO: arxivda $f yo'q — deploy to'xtatildi."; exit 1; }
done

cd "$APP"
log "Bazaning zaxira nusxasi: backups/predeploy-$TS.dump"
$COMPOSE exec -T db pg_dump -U pizzashop -Fc pizzashop > "backups/predeploy-$TS.dump"
find backups -name 'predeploy-*.dump' -mtime +7 -delete

log "Kod yangilanmoqda..."
rsync -a --delete --exclude '.env' --exclude 'backups/' "$TMP"/ "$APP"/

# Muammo bo'lsa qaytish uchun — hozirgi ishlayotgan image
docker image inspect pizzashop:latest >/dev/null 2>&1 && docker tag pizzashop:latest pizzashop:previous

log "Image yig'ilmoqda va servislar qayta ishga tushmoqda (migrate avtomatik)..."
$COMPOSE up -d --build --remove-orphans

log "Sayt tekshirilmoqda..."
HOST=$(grep -E '^DJANGO_ALLOWED_HOSTS=' .env | cut -d= -f2 | cut -d, -f1)
ok=0
for i in $(seq 1 24); do
    if docker exec pizzashop-web-1 python -c "import sys,urllib.request as u; sys.exit(0 if u.urlopen(u.Request('http://127.0.0.1:8000/healthz/', headers={'Host': '$HOST'}), timeout=5).status == 200 else 1)" 2>/dev/null; then
        ok=1; break
    fi
    sleep 5
done

if [ "$ok" != 1 ]; then
    log "XATO: sayt 2 daqiqada javob bermadi. Oldingi versiyaga qaytarilmoqda..."
    $COMPOSE logs --tail 40 web || true
    if docker image inspect pizzashop:previous >/dev/null 2>&1; then
        docker tag pizzashop:previous pizzashop:latest
        $COMPOSE up -d --no-build
    fi
    exit 1
fi

docker image prune -f >/dev/null 2>&1 || true
$COMPOSE ps --format '{{.Service}}: {{.Status}}'
log "Tayyor: yangi versiya ishlayapti."

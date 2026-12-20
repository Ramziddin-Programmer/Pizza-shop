# PizzaShop — serverga chiqarish (Docker)

Bitta VPS (Ubuntu 22.04+, kamida 2 GB RAM) uchun. Hammasi `docker-compose.yml` da:

| Servis | Vazifasi |
|---|---|
| `caddy` | HTTPS (Let's Encrypt sertifikatini o'zi oladi va yangilaydi), `/media/` fayllari |
| `web` | Django + daphne (ASGI: HTTP va WebSocket `/ws/staff/`; statik fayllar — WhiteNoise) |
| `migrate` | Har deployda migratsiyalar, keyin to'xtaydi |
| `bot` | Telegram bot — mijozlar va adminlar guruhi (`python -m bot`) |
| `courierbot` | Kuryer boti (`python manage.py runcourierbot`, `TELEGRAM_COURIER_BOT_TOKEN`) |
| `scheduler` | Fon vazifalari: kuryer biriktirish va "Qabul qilaman" muddati (30–60 s), kuryer lokatsiyasi, to'lanmagan buyurtmalarni bekor qilish (5 daq.), botlar tirikligini tekshirish (1 daq.), tozalash va shaxsiy ma'lumotlar muddati (kuniga) |
| `db` | PostgreSQL 16: `pizzashop` (bitta baza: buyurtmalar, menyu, foydalanuvchilar, Audit Log) |
| `redis` | Kesh (SMS kodlar, rate limit), WebSocket kanal qatlami (bot → panellar), bot holatlari (chat rejimi) |
| `backup` | Har kuni bazaning nusxasi `./backups/` ga, 14 kundan eskilari o'chiriladi |

## 1. Birinchi marta

```bash
git clone <repo> pizzashop && cd pizzashop
cp .env.example .env
```

`.env` da albatta to'ldiring:

```
DJANGO_SECRET_KEY=<uzun tasodifiy satr>        # python -c "import secrets; print(secrets.token_urlsafe(50))"
DJANGO_DEBUG=False
DJANGO_ALLOWED_HOSTS=pizzashop.uz,www.pizzashop.uz
DOMAIN=pizzashop.uz
SITE_URL=https://pizzashop.uz/
WEBAPP_URL=https://pizzashop.uz/webapp/
POSTGRES_PASSWORD=<kuchli parol>
SMS_BACKEND=eskiz
ESKIZ_EMAIL=...
ESKIZ_PASSWORD=...
TELEGRAM_BOT_TOKEN=...
TELEGRAM_ADMIN_CHAT_ID=...
```

Tavsiya etiladi: `TELEGRAM_ALERT_CHAT_ID` va/yoki `SENTRY_DSN` (6-bo'lim — Monitoring), `EMAIL_*` (7-bo'lim — Email).
Ixtiyoriy: `VAPID_PUBLIC_KEY` / `VAPID_PRIVATE_KEY` (push-bildirishnomalar):

```bash
docker compose run --rm web python manage.py generate_vapid_keys   # chiqqan 2 qatorni .env ga
```

DNS: domenning `A` yozuvi serverning IP siga qarashi kerak (80 va 443 portlar ochiq).

```bash
docker compose up -d --build
docker compose run --rm web python manage.py create_superadmin --username boss --email boss@pizzashop.uz   # bir martalik parol chiqaradi
docker compose run --rm web python manage.py check --deploy    # pizzashop.W00x ogohlantirishlari bo'lmasin
```

## 2. Yangilash

```bash
git pull
docker compose up -d --build      # migrate avtomatik ishlaydi, keyin web/bot/scheduler qayta ishga tushadi
```

## 3. Kundalik ishlar

```bash
docker compose ps                         # hammasi "healthy"?
docker compose logs -f web                # loglar
curl https://pizzashop.uz/healthz/        # {"ok": true, "default": "ok", "cache": "ok"}
curl https://pizzashop.uz/healthz/?deep=1 # + "scheduler", "bot", "courierbot": "ok" | "stale"
```

Bazani zaxiradan tiklash:

```bash
docker compose exec -T db pg_restore -U pizzashop -d pizzashop --clean < backups/pizzashop-YYYYMMDD-HHMM.dump
```

`./backups/` ni boshqa joyga ham (masalan, rclone bilan bulutga) muntazam ko'chiring — server diski buzilsa, nusxalar ham yo'qoladi.

`backup` servisi faqat bazani saqlaydi. Yuklangan rasmlar va video (`media` volume) uchun, masalan, haftasiga bir marta:

```bash
docker compose run --rm -v "$PWD/backups:/backups" web tar czf /backups/media-$(date +%Y%m%d).tar.gz -C /app media
```

## 4. SQLite dan PostgreSQL ga ko'chish (mavjud ma'lumotlar bilan)

```bash
# lokal kompyuterda (SQLite):
python manage.py merge_auth_db        # eski ikki bazali o'rnatma bo'lsa (auth_secure.sqlite3) — bir marta
python manage.py dumpdata --natural-foreign --exclude contenttypes --exclude auth.permission --exclude sessions -o data.json
# serverda (faylni ko'chirib, migrate dan keyin):
docker compose run --rm web python manage.py loaddata data.json
```

Rasmlarni ham ko'chiring: lokal `media/` → `docker compose cp media/. web:/app/media/`.

## 6. Monitoring

Uch qatlam — birini ham tashlab ketmang:

1. **Tashqi uptime monitor** (butun server o'chsa ham xabar beradigan yagona yo'l). [UptimeRobot](https://uptimerobot.com) yoki [Better Stack](https://betterstack.com) — bepul tarif yetadi:
   - HTTP monitor: `https://<domen>/healthz/?deep=1`, oraliq 5 daqiqa, kutilgan javob 200;
   - ogohlantirish: Telegram yoki email.
   `?deep=1` baza va keshdan tashqari `scheduler`, `bot`, `courierbot` jarayonlari oxirgi 5 daqiqada signal berganini ham tekshiradi (Redis kerak — docker-compose beradi). Docker healthcheck esa oddiy `/healthz/` ishlatadi (bot to'xtasa web qayta ishga tushmasin).
2. **Xatolar Telegramga** (`apps/core/monitoring.py`). Yangi guruh oching (yoki shaxsiy chat), asosiy botni qo'shing, `/chatid` yozing va `.env` ga:
   ```
   TELEGRAM_ALERT_CHAT_ID=-100...
   ```
   Shundan keyin: saytdagi har bir ERROR (500 xato, fon vazifasi xatosi, SMTP xatosi...) guruhga keladi — bir xil xato 10 daqiqada bir martadan ko'p emas; bot yoki kuryer boti 5 daqiqa jim qolsa "⚠️ ishlamayapti", tiklanganda "✅ qayta ishlayapti". Admin (operatorlar) guruhini ishlatmang — texnik xabarlar buyurtmalar orasida yo'qoladi.
3. **Sentry** (ixtiyoriy, batafsil traceback uchun): sentry.io → Project (Django) → Client Keys (DSN) → `.env` da `SENTRY_DSN=...`. Mijozlarning telefon / IP manzili yuborilmaydi (`send_default_pii=False`).

`check --deploy` ikkalasi ham (`SENTRY_DSN`, `TELEGRAM_ALERT_CHAT_ID`) bo'sh bo'lsa `pizzashop.W007` deb ogohlantiradi.

## 7. Email

Email faqat bitta joyda kerak: **Super Admin parolini unutganda** `/staff/login/` → "Parolni email orqali tiklash" (boshqa xodimlarning parolini Super Admin paneldan tiklaydi). Email sozlanmagan bo'lsa bu havola ko'rinmaydi, `check --deploy` `pizzashop.W006` deb ogohlantiradi; Super Admin parolini serverda tiklash: `docker compose run --rm web python manage.py create_superadmin --username <login>`.

Gmail misolida (2 bosqichli tasdiqlash yoqilgan bo'lishi kerak → myaccount.google.com → Security → App passwords → 16 belgili parol):

```
EMAIL_HOST=smtp.gmail.com
EMAIL_PORT=587
EMAIL_USE_TLS=True
EMAIL_HOST_USER=sizning@gmail.com
EMAIL_HOST_PASSWORD=<16 belgili app password>
DEFAULT_FROM_EMAIL=PizzaShop <sizning@gmail.com>
```

Boshqa variantlar: Brevo, Mailgun (587, TLS), Yandex 360 (`EMAIL_HOST=smtp.yandex.ru`, `EMAIL_PORT=465`, `EMAIL_USE_SSL=True`). Tekshirish:

```bash
docker compose run --rm web python manage.py sendtestemail siz@mail.uz
```

Super Admin hisobida email bo'lishi shart (`create_superadmin --email ...` yoki admin panelda).

## 8. Eslatmalar

- **SMS (Eskiz.uz):** kabinetda matn shablonini oldindan tasdiqlatish kerak, masalan `PizzaShop: tasdiqlash kodi 1234` (uz/ru/en uchun alohida). SMS ishlamasa mijozlar buyurtma bera olmaydi — vaqtincha `PHONE_VERIFICATION_REQUIRED=False` qilish mumkin.
- **Rate limit:** buyurtma — bitta IP dan daqiqasiga 10, SMS kod — raqamga 60 soniyada 1 / soatiga 5, IP ga soatiga 10.
- **Eskiz test rejimi:** `ESKIZ_TEST_MODE=True` — akkaunt faollashmaguncha Eskiz faqat "Bu Eskiz dan test" matnini qabul qiladi; SMS shu matn bilan ketadi, kod esa saytdagi SMS oynasida ko'rinadi. **Yolg'on buyurtmadan himoya faqat `False` da ishlaydi** (`check --deploy` W004 ogohlantiradi).
- **Real-time panellar:** Oshxona / Menejer / Kuryer ekranlari WebSocket orqali darhol yangilanadi va ovoz chaladi. Botdagi o'zgarishlar (kuryer "✅" bosdi) panellarga darhol yetishi uchun `REDIS_URL` shart — aks holda bir necha soniyalik polling bilan yetadi.
- **Kuryer boti:** birinchi marta `/start` → login → parol → "📱 Raqamni tasdiqlash" (README → "Kuryerni Telegram botga ulash"). Keyin "🟢 Ishni boshlash" → lokatsiya. Buyurtmalar avtomatik tushib turishi uchun kuryer **jonli lokatsiya** ulashgani ma'qul: GPS `COURIER_ASSIGN_GPS_MAX_AGE_SECONDS` (standart 15 daqiqa) dan eskirsa avtomatik taqsimlashga kirmaydi, `COURIER_STALE_MINUTES` (30 daqiqa) yangilanmasa — avtomatik Offline.
- **Chek:** har buyurtma kartochkasidagi 🖨 — 80 mm termoprinter uchun chek (QR: mijoz kuzatuvi va kuryer marshruti).
- **Push:** faqat HTTPS da ishlaydi; iPhone'da — sayt "Ekranga qo'shish" orqali o'rnatilgandan keyin (iOS 16.4+). Telegram Mini App ichida push yo'q (u yerda bot xabar beradi).

## Umumiy server (pizza-shop.eduly.uz — 139.59.132.176)

Bu serverda boshqa loyihalar ham bor, 80/443 portlar **fleetwatch** loyihasining Caddy'si qo'lida (`/root/fleet/Caddyfile`).
Shuning uchun PizzaShop o'z Caddy'sisiz ishlaydi: `deploy/docker-compose.shared.yml` (har servisga xotira chegarasi) +
ichki `proxy` (`deploy/Caddyfile.shared`: `/media/` — diskdan, qolgani → web). Umumiy Caddyfile'da bitta blok:
`pizza-shop.eduly.uz { reverse_proxy pizzashop-proxy:80 }`.

```bash
# Kod: /opt/pizzashop  (.env — faqat serverda, chmod 600)
cd /opt/pizzashop
C="docker compose -f deploy/docker-compose.shared.yml --project-directory ."
$C ps                     # holat
$C logs -f --tail 50 web  # loglar (bot, courierbot, scheduler ...)
$C up -d --build          # yangilash (kod yuklangandan keyin; migrate avtomatik)
```

Zaxira nusxalar: `/opt/pizzashop/backups/` (har kuni, 14 kun). Kompyuterdagi `start_all.bat` ni ishga tushirmang —
botlar serverda ishlaydi, bitta token ikki joyda ishlasa Telegram "Conflict" beradi.

### Avtomatik deploy (GitHub Actions)

`main` ga push → testlar (SQLite + PostgreSQL) va Docker build → `deploy` bosqichi kodni (`git archive`) SSH orqali
serverga yuboradi. Serverdagi kalit `restrict,command="/usr/local/bin/pizzashop-deploy"` bilan cheklangan — u bilan
faqat `deploy/server-deploy.sh` ishlaydi: bazaning zaxira nusxasi (`backups/predeploy-*.dump`, 7 kun) → kod
(`.env` va `backups/` tegilmaydi) → build → sayt tekshiruvi; sayt tirilmasa — oldingi image'ga qaytadi.
Skript o'zgarsa, serverga qayta nusxalang: `scp deploy/server-deploy.sh root@<server>:/usr/local/bin/pizzashop-deploy`.
GitHub Secrets: `DEPLOY_SSH_KEY` (deploy kalitining maxfiy qismi), `DEPLOY_KNOWN_HOSTS` (`ssh-keyscan -t ed25519 <server>`).

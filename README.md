# PizzaShop — Django + Alpine.js + Aiogram 3

## Loyiha tuzilmasi

```
pizzashop/
├── manage.py
├── requirements.txt
├── .env.example              # .env ga nusxalab, qiymatlarni to'ldiring
├── config/                   # Django sozlamalari
│   ├── settings.py           # SQLite (default) / PostgreSQL (DATABASE_URL)
│   ├── urls.py
│   ├── asgi.py / wsgi.py
├── apps/
│   ├── core/                 # SiteSettings (ish vaqti, keshbek %, oshxona koordinatasi), Event, landing sahifa
│   ├── accounts/             # User (telefon bilan login), Address, BonusTransaction, kabinet
│   ├── catalog/              # Category, Product (stop-list), ProductSize (22/28/33), Ingredient
│   ├── orders/               # Order, OrderItem, OrderStatusHistory, PromoCode, DeliveryTariff
│   │   └── services.py       # (2-bosqich) savatcha → buyurtma, narx/yetkazish/promokod hisobi
│   ├── payments/             # Payment modeli (naqd / Click / Payme). Click va Payme merchant API hali ulanmagan
│   ├── branches/             # Filiallar, kuryer smenalari, avtomatik kuryer biriktirish
│   ├── dashboard/            # Xodimlar panellari: Super Admin, Menejer, Oshxona (KDS), Kuryer, moliya, ombor
│   ├── notifications/        # Telegram, SMS (Eskiz), Web Push
│   └── audit/                # Audit Log (faqat qo'shiladi, o'zgartirib bo'lmaydi)
├── bot/                      # Aiogram 3 — Django ORM ga to'g'ridan-to'g'ri ulanadi
│   ├── main.py               # mijozlar boti (python -m bot)
│   ├── courier_bot.py        # kuryer boti (python manage.py runcourierbot)
│   ├── handlers/             # /start, menyu, buyurtmalar, admin tugmalari, kuryer, relay chat
│   ├── keyboards/
│   └── middlewares/
├── templates/                # Django shablonlari (Tailwind + Alpine.js)
│   ├── partials/             # navbar, footer, pizza-card, cart-drawer, video-modal
│   ├── accounts/             # login, signup, profile, order history
│   └── orders/               # checkout, live tracking
├── static/                   # css/, js/ (Alpine komponentlari), img/ (WebP)
└── media/                    # admin yuklagan rasmlar
```

## Ma'lumotlar bazasi sxemasi (qisqa)

| Model | Vazifasi |
|---|---|
| `core.SiteSettings` | Bitta yozuv: ish vaqti (`is_open()`), keshbek %, bonus bilan to'lash chegarasi, oshxona koordinatasi, min. buyurtma |
| `core.Event` | "Events" bo'limi kartochkalari |
| `accounts.User` | Login = telefon (+998…). `telegram_id` orqali bot bilan bog'lanadi. `bonus_balance` |
| `accounts.Address` | Saqlangan manzillar (lat/lng bilan) |
| `accounts.BonusTransaction` | Bonus tarixi; `apply()` balansni atomar o'zgartiradi |
| `catalog.Category` / `Product` / `ProductSize` / `Ingredient` | Menyu. `Product.is_available=False` → stop-list |
| `catalog.RecipeItem` | Retsept: taomning bir porsiyasiga masalliq (masalan, pitsa 28 sm — pomidor 300 g). Super Admin: `/dashboard/inventory/` |
| `catalog.IngredientStock` | Har filial omboridagi qoldiq. Oshpaz buyurtmani tayyorlay boshlaganda retsept bo'yicha o'sha filialdan ayriladi; buyurtma berishda qoldiq (band qilingani bilan) tekshiriladi |
| `catalog.BranchProductStop` | Masalliq tugagani uchun shu filialdagi avtomatik stop-list (kirimdan keyin o'zi o'chadi) |
| `orders.DeliveryTariff` | Masofaga qarab yetkazish narxi (`for_distance()`) |
| `orders.PromoCode` | Foiz / summa / bepul yetkazish, limitlar, muddat (`validate_for()`, `calculate_discount()`) |
| `orders.Order` | Narxlar snapshot, status oqimi: Qabul qilindi → Tayyorlanmoqda → Yo'lda → Yetkazildi (`set_status()`) |
| `orders.OrderItem` | Taom nomi/narxi buyurtma paytidagi holatda saqlanadi |
| `orders.OrderStatusHistory` | Holat o'zgarishlari tarixi (kim, qachon) |
| `payments.Payment` | Naqd / Click / Payme tranzaksiyalari (Payme state, vaqtlar ms da) |

Barcha summalar **so'mda** (`DecimalField`).

## Ishga tushirish

```bash
python -m venv .venv
.venv\Scripts\activate            # Windows
pip install -r requirements.txt
copy .env.example .env            # va qiymatlarni to'ldiring
python manage.py migrate
python manage.py seed_menu               # yangi o'rnatishda: boshlang'ich menyu, Events, tariflar (mavjudlariga tegmaydi)
python manage.py create_superadmin       # birinchi Super Admin; qolgan xodimlar panelda qo'shiladi
python manage.py runserver
```

## Frontend (landing sahifa)

- Shablonlar: `templates/base.html`, `templates/core/home.html`, `templates/partials/*`
- Alpine.js komponentlari: `static/js/app.js` (savatcha, filtr, kartochka narxi, video pleyer, ish vaqti)
- Tailwind manbasi: `static/src/input.css` → build natijasi `static/css/app.css` (repoda bor, Node shart emas)

CSS ni o'zgartirganda qayta build qilish:

```bash
npm install
npm run watch:css     # ishlab chiqishda
npm run build:css     # production uchun (minify)
```

Rasmlarni dizayn maketidan qayta yaratish (WebP + siqilgan video, ffmpeg kerak):

```bash
python tools/build_demo_assets.py   # dizayn rasmlari (static/img) va seed_menu rasmlari
```

Dekoratsiyalar (bekon, tuxum, shaurma, kofe) — [Microsoft Fluent Emoji](https://github.com/microsoft/fluentui-emoji) 3D, MIT litsenziya.

## 2-bosqich: navbar, ko'p tillilik, login va rollar

**Tillar.** O'zbekcha — `/`, ruscha — `/ru/`, inglizcha — `/en/`. Navbar'dagi tugma o'sha sahifaning boshqa tildagi manziliga o'tkazadi.

- Interfeys matnlari: `locale/<til>/LC_MESSAGES/django.po` (shablon va Python) va `djangojs.po` (JS).
- Bazadagi matnlar (taom, kategoriya, masalliq, Events, promokod tavsifi): django-modeltranslation, admin'da `_uz / _ru / _en` maydonlari.

Yangi matn qo'shganda (GNU gettext o'rnatish shart emas):

```bash
python tools/i18n.py extract   # yangi matnlarni .po fayllarga qo'shadi
# locale/uz/... va locale/ru/... dagi bo'sh msgstr larni to'ldiring
python tools/i18n.py compile   # .po → .mo
python tools/i18n.py status    # nima tarjima qilinmagan
```

**Login.** Mijozlar — telefon raqam + SMS kod (parolsiz) yoki Telegram Mini App ichida avtomatik. `/auth/google/` endpointi bor, lekin saytda Google tugmasi hozir ko'rsatilmaydi. Xodimlar — `/staff/login/` (yoki modalning "Xodimlar" yorlig'i): bitta maydon — login, email yoki telefon (`+998 90 123 45 67`, `901234567`) va parol. 5 ta xato urinishdan keyin 15 daqiqa blok (django-axes).

**Xodim parolini unutsa.** Menejer, oshpaz, kuryer — Super Admin paneldan "Parolni tiklash" (bir martalik vaqtinchalik parol). Super Admin — `/staff/login/` dagi "Parolni email orqali tiklash" (email sozlangan bo'lsa, `docs/DEPLOY.md → Email`) yoki serverda `python manage.py create_superadmin --username <login>` (yangi bir martalik parol beradi).

**Xodim hisoblari.** Tayyor test hisoblar yo'q. Birinchi Super Admin — `python manage.py create_superadmin`; menejer, oshpaz va kuryerlarni Super Admin paneldan (Xodimlar) qo'shadi va har biriga kuchli parol beradi. Kirgandan keyin rolga qarab yo'naltiriladi: Super Admin → `/admin/` (chap menyuli boshqaruv paneli; eski `/dashboard/admin/` ham shu yerga yo'naltiradi, analitika — `/dashboard/admin/analytics/`), Menejer → `/dashboard/manager/` (chap menyuli panel: filial statistikasi; jonli xarita — `/dashboard/manager/map/`, stop-list — `/dashboard/manager/menu/`), Kuryer → `/dashboard/courier/`, Oshpaz → `/dashboard/kitchen/`, mijoz — saytda qoladi (kabinet `/profile/`).

**Kuryerni Telegram botga ulash** (alohida kuryer boti, `TELEGRAM_COURIER_BOT_TOKEN`). Super Admin yoki menejer kuryer hisobini ochadi: login, parol va telefon raqami. Kuryer botda `/start` → loginini yuboradi → parolini yuboradi (parolli xabar darhol o'chiriladi) → "📱 Raqamni tasdiqlash" tugmasini bosadi. Telegram tasdiqlagan raqam hisobdagi raqamga mos kelsa, kuryer menyusi ochiladi. Tezkor yo'l: `/login <login> <parol>`. Yangi qurilmadan kirilsa menejerga xabar boradi ("🚫 Chiqarib yuborish" tugmasi bilan).

**Kuryer botida buyurtma oqimi.**
- Yangi buyurtma kelganda kuryer "✅ Qabul qilaman" yoki "❌ Ololmayman" ni bosadi. `COURIER_ACCEPT_TIMEOUT_MINUTES` ichida javob bo'lmasa, buyurtma keyingi bo'sh kuryerga o'tadi; bo'sh kuryer qolmasa, menejerga xabar boradi.
- "✅ Yetkazib berildi" uchun kuryer mijozdan 4 xonali kodni so'raydi. Mijoz kodni kuzatish sahifasida va Telegram xabarida ko'radi. 5 marta xato kiritilsa, buyurtmani menejer yopadi.
- Kuryer "Keldim" yoki "Yetkazildi" ni manzildan uzoqda bossa, bu Audit Log'ga yoziladi va menejerga xabar boradi.
- Lokatsiyasi uzoq yangilanmagan kuryer avtomatik Offline qilinadi. Jonli lokatsiya tugashidan oldin eslatma keladi.
- Bo'sh kuryer yo'q bo'lsa, bir yo'nalishdagi buyurtma hali olib ketilmagan buyurtmasi bor kuryerga qo'shiladi.
- Buyurtma yopilganda kuryer chatidagi kartochka qisqa matnga almashadi va lokatsiya xabari o'chiriladi.
- "🔴 Offline" bosilganda smena yakuni chiqadi.
- "🌐 Til / Язык" tugmasi bilan bot tili o'zbekcha yoki ruscha bo'ladi.

Ruxsatlar serverda tekshiriladi (`apps/accounts/permissions.py`: `RoleRequiredMixin`, `role_required`): kirmagan odam bosh sahifadagi Log in oynasiga qaytariladi, boshqa rol — 403. Har bir rol faqat o'z bosh sahifasiga kiradi (kuryer `/dashboard/admin/analytics/` ga kira olmaydi). Django admin'ga faqat Super Admin kiradi.

**Audit Log.** `<admin>/audit/auditlog/` — xodimlarning kirishi, muvaffaqiyatsiz urinishlar, admin'dagi har bir o'zgarish (oldingi → yangi qiymat), buyurtma holati va bekor qilinishi. Yozuvlarni hech kim o'zgartira yoki o'chira olmaydi.

**Parolni tiklash.** DEBUG da xat konsolga chiqadi; productionda `.env` dagi `EMAIL_*` sozlamalari kerak.

**Testlar:**

```bash
python manage.py test apps
```

## Telegram bot va Mini App

Bot `bot/` papkasida (Aiogram 3), Django ORM orqali sayt bilan bitta bazada ishlaydi. Barcha kalitlar `.env` da:
`TELEGRAM_BOT_TOKEN`, `TELEGRAM_ADMIN_CHAT_ID`, `WEBAPP_URL`.

```bash
python -m bot          # botni ishga tushirish (runserver bilan parallel, alohida terminalda)
```

| Joy | Nima qiladi |
|---|---|
| `bot/handlers/customer.py` | `/start` (salomlashuv + Web App tugmasi), telefon ulashish, 📦 buyurtmalar, 🎁 keshbek |
| `bot/handlers/admin.py` | Guruhdagi tugmalar → buyurtma holati; `/chatid` — guruh ID sini bilish |
| `apps/accounts/telegram_auth.py` | Web App `initData` va Login Widget imzosini tekshirish, profilni telegram_id / telefon bo'yicha bog'lash |
| `apps/notifications/telegram.py` | Yangi buyurtma → admin guruhi (tugmalar bilan); holat o'zgarsa → mijozga xabar + guruhdagi xabar yangilanadi |
| `/webapp/` | Mini App kirish nuqtasi: Telegram ichida ochilganda parolsiz avtomatik kirish |

**Admin guruhi:** botni guruhga qo'shing → guruhda `/chatid` yozing → chiqqan sonni `.env` dagi `TELEGRAM_ADMIN_CHAT_ID` ga yozing → bot va `runserver` ni qayta ishga tushiring.
Menejerning Telegram akkaunti botda telefon ulashgan bo'lsa (xodim profilidagi telefon bilan bir xil), holat tarixida uning nomi yoziladi.

**Lokal HTTPS (Mini App faqat HTTPS ochadi):**

```bash
python manage.py runserver 8000
ngrok http 8000                                   # yoki: cloudflared tunnel --url http://localhost:8000
# .env:  WEBAPP_URL=https://<berilgan-domen>/webapp/   → runserver va botni qayta ishga tushiring
```

**Log in with Telegram (sayt):** @BotFather → `/setdomain` → botni tanlang → saytning domenini yuboring (ngrok domeni yoki production domen). Domen o'zgarsa, qayta `/setdomain` qiling. (Backend `/auth/telegram/widget/` tayyor, lekin kirish oynasida widget tugmasi hozir yo'q.)

## 2026-12-08: xavfsizlik, production, SEO, konversiya, PWA

| Imkoniyat | Qayerda |
|---|---|
| **SMS kod (OTP)**: buyurtmadan oldin telefon tasdiqlanadi (Eskiz.uz). Telegram orqali ulashilgan raqam qayta so'ralmaydi. Lokal (`DEBUG`) — kod savatchada ko'rinadi | `apps/accounts/otp.py`, `apps/notifications/sms.py` |
| **Mijozning o'zi bekor qilishi** — oshxona boshlamaguncha va to'lanmagan bo'lsa; bonus va promokod qaytadi | `apps/orders/customer.py → cancel_order_view` |
| **Buyurtmani baholash**: buyurtma + kuryer (1–5), tez teglar, izoh; past baho — admin guruhiga | `OrderRating`, admin: *Buyurtma baholari* |
| **Rate limit**: buyurtma, narx, SMS, sharh, bekor qilish API lari | `apps/core/ratelimit.py` |
| **Docker**: caddy (HTTPS), daphne (ASGI), bot, scheduler, postgres, redis, kunlik backup | `docker-compose.yml`, `docs/DEPLOY.md` |
| **Fon vazifalari** (cron o'rniga) | `python manage.py run_scheduler` |
| **Monitoring**: Sentry, xatolar haqida Telegram ogohlantirishi (`TELEGRAM_ALERT_CHAT_ID`), bot/scheduler heartbeat, `/healthz/` va `/healthz/?deep=1`, `check --deploy` ogohlantirishlari | `apps/core/monitoring.py`, `apps/core/checks.py`, `docs/DEPLOY.md → Monitoring` |
| **Taom sahifasi** `/menu/<slug>/`: Open Graph, schema.org Product, o'xshash taomlar | `apps/catalog/pages.py` |
| **`sitemap.xml`** (3 til, hreflang), **`robots.txt`**, Restaurant JSON-LD | `apps/core/sitemaps.py` |
| **Menyuda qidiruv** (nom, tarkib, kombo ichidagilar) | `static/js/app.js → menuFilter` |
| **Kombo / to'plamlar**: admin'da taom → "Kombo tarkibi"; ombor tarkib bo'yicha ayriladi | `ComboItem` |
| **Yarim-yarim pitsa** (narx — qimmatroq yarmi) va **xamir turi** (an'anaviy / yupqa) | `services.py → Line` |
| **Savatchada "Buyurtmangizga qo'shing"** — ichimlik, sous, desertlar (pitsa bo'lmagan taomlar) | `services.py → upsell_items` |
| **PWA**: telefonga o'rnatish, oflayn sahifa, **push-bildirishnomalar** (`generate_vapid_keys`) | `apps/core/pwa.py`, `templates/pwa/sw.js`, `apps/notifications/push.py` |
| **Do'stingni taklif qil**: `?ref=KOD`, do'stning 1-buyurtmasi yetkazilgach ikkalasiga bonus (Sayt sozlamalari → taklif bonusi) | `apps/orders/referral.py`, kabinet |

Yangi muhit o'zgaruvchilari — `.env.example` ning oxirida.

## Telegram'da kuryer, relay chat, QR chek, real-time panellar

| Imkoniyat | Qayerda |
|---|---|
| **Kuryer menyusi botda**: 🟢 Online (lokatsiya so'raladi, jonli lokatsiya ham qabul qilinadi) · 🔴 Offline · 📦 Mening buyurtmalarim · 💰 Bugungi hisobot | `bot/handlers/courier.py`, `bot/courier_services.py` |
| **Ketma-ket tugmalar**: 📦 Oldim → 🛵 Yo'ldaman → 📍 Keldim → ✅ Yetkazib berildi — holat bazada o'zgaradi, mijozga kuryer telefoni bilan xabar | `apps/notifications/telegram.py → courier_keyboard` |
| **Relay chat**: "💬 Kuryerga / Mijozga xabar yozish" — matn, lokatsiya, rasm, ovoz bot orqali; yetkazilgach yopiladi; nusxasi admin'da (Buyurtma → chat) | `bot/handlers/chat.py`, `OrderMessage` |
| **QR-kodli chek** (80 mm): oshxona, kuryer, menejer kartochkalarida 🖨 | `/dashboard/orders/<id>/receipt/`, `apps/dashboard/receipt_views.py` |
| **WebSocket**: KDS, Menejer, Kuryer panellari sahifani yangilamasdan yangilanadi + ovoz; "● Live" belgisi | `config/asgi.py`, `apps/dashboard/consumers.py`, `realtime.py`, `static/js/staff.js` |
| **Eskiz test rejimi** `ESKIZ_TEST_MODE=True` | `apps/notifications/sms.py` |
| **SQLite (lokal) / PostgreSQL (`DATABASE_URL`)** | `config/settings.py → database()` |

Lokal: `python manage.py runserver` endi daphne orqali (WebSocket bilan) ishlaydi.

## Xodimlar paneli: yagona qobiq va menyu

- **Yagona qobiq** — `templates/dashboard/panel_base.html`: chap menyu (har sahifada doim turadi; telefonda ☰), tepa panel (sahifa nomi, Light/Dark, Chiqish), xabarlar. Barcha ichki bo'limlar `{% extends "dashboard/panel_base.html" %}` + `{% block panel %}`.
- **Yagona menyu** — `apps/dashboard/menu.py`: bandlar va qaysi rol ko'rishi. Shu manbadan ham qobiq menyusi, ham Django admin (Super Admin) yon menyusi quriladi. Yangi bo'lim — bitta qator.
- **Rollar:** Super Admin — bosh sahifasi Django admin (manzili `.env` → `DJANGO_ADMIN_URL`, standart `/admin/` emas; `/dashboard/admin/` unga yo'naltiradi — ma'lumotlar bilan ishlash), ish panellari qobiqda; Menejer — `/dashboard/manager/` (filial statistikasi), faqat o'z filiali; oshpaz — oshxona ekrani (to'liq ekranli KDS, qobiqsiz); ofitsiant / boshqa — o'z bosh sahifasi.
- **Stop-list** — `/dashboard/manager/menu/`: menejer taomni o'z filialida to'xtatadi — sababi va muddati bilan (kun oxirigacha / 2 soat / qo'lda qaytarilguncha). Muddati o'tgani avtomatik hisobdan chiqadi. Masalliq tugagani uchun avtomatik to'xtaganlari ombor kirimi bilan qaytadi. Mijoz savatchada va menyuda (manzili / filiali ma'lum bo'lsa) "bu filialda vaqtincha yo'q" ogohlantirishini oldindan ko'radi; yakuniy tekshiruv — serverda.

## Testlar va CI

```bash
python manage.py test apps          # ~350 ta test
```

GitHub'ga yuklangach `.github/workflows/ci.yml` har push va pull request'da avtomatik ishlaydi: `check`, migratsiyalar to'liqligi, tarjimalar, testlar (SQLite va PostgreSQL 16 da) va Docker image yig'ilishi. Natija — GitHub → Actions.

## Hali qilinmagan

- **Click / Payme** — `Payment` modeli bor, merchant API (`click.py`, `payme.py`) yozilmagan; hozir naqd to'lov ishlaydi.
- **SMS** — Eskiz akkaunti test rejimida (`ESKIZ_TEST_MODE=True`); faollashgach `False`.
- **Google / Apple bilan kirish** — Google uchun backend (`/auth/google/`) tayyor, kirish oynasida tugma yo'q; Apple yo'q.

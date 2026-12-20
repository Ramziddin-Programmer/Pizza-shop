# PizzaShop — Arxitektura

> **Hozirgi holat (2026-12-11).** Bu hujjat dastlabki reja sifatida yozilgan. Amalda ba'zi qarorlar soddaroq yo'l bilan bajarildi — quyidagi jadval haqiqiy holatni ko'rsatadi; pastdagi bo'limlarda reja bilan farq qilgan joylarda shu jadvalga ishoning.
>
> | Rejada | Amalda | Qayerda |
> |---|---|---|
> | Celery + Redis (fon vazifalari) | `run_scheduler` (bitta jarayon, oddiy sikl) + Telegram xabarlari fon oqimida (`threading`, `transaction.on_commit`). Qayta urinish yo'q | `apps/core/management/commands/run_scheduler.py`, `apps/notifications/telegram.py` |
> | DRF, `/api/` router | Oddiy Django JSON view'lar (`/api/checkout/...`, `/api/orders/<uuid>/...`), narx har doim serverda hisoblanadi | `apps/orders/urls.py`, `apps/orders/views.py` |
> | django-allauth (Google, Apple) | Google — o'zimiz yozgan backend (`/auth/google/`, UI tugmasi yo'q); Apple — yo'q. Mijozlar asosan telefon + SMS kod bilan kiradi | `apps/accounts/google_auth.py`, `phone_views.py` |
> | Nginx | Caddy (HTTPS avtomatik) + daphne (ASGI) + WhiteNoise | `deploy/Caddyfile`, `Dockerfile` |
> | Yandex Maps yoki Leaflet | Leaflet + OpenStreetMap | `static/js/app.js` |
> | `webapp`, `api` alohida app'lar | Yo'q: Mini App — sayt sahifalari (`/webapp/`), API — app'lar ichida | — |
> | Kuryer — sayt paneli | Sayt paneli + alohida **kuryer Telegram boti** (login, GPS, qabul qilish, yetkazish kodi) | `bot/courier_bot.py`, `bot/handlers/courier.py` |
> | — | Qo'shimcha: filiallar va ombor (retsept bo'yicha), KDS, moliya hisobotlari (Excel), PWA va push, Audit Log, monitoring | `apps/branches`, `apps/catalog/inventory.py`, `apps/dashboard`, `apps/core/monitoring.py` |
> | Click / Payme | **Hali yozilmagan** (faqat `Payment` modeli) | `apps/payments` |

> Holati: 2026-12-02. 1-bosqich (modellar, landing sahifa, demo ma'lumotlar) va 2-bosqich (sticky navbar, UZ/RU/EN, login va rollar, Audit Log, Django admin) tayyor.
> Bu hujjat yangi TZ bo'yicha qolgan ishlarni va loyihaning yakuniy ko'rinishini belgilaydi.
> Oxirgi yangilanish: qotib turuvchi navbar, ko'p tillilik (UZ/RU/EN) va qayta buyurtma berish qo'shildi (6.4–6.6 bo'limlar).

> 2026-12-03: savatchada checkout qo'shildi — buyurtma turi (yetkazib berish / olib ketish / dasturxon band qilish), xaritadan manzil (Leaflet + OSM, GPS koordinata), masofaga qarab yetkazish narxi, promokod, keshbek, telefon, izoh, to'lov turi. Menejer / Super Admin uchun `/dashboard/promotions/` (Baxtli soatlar, Telegram aksiya xabarlari), menejer doskasida koordinatalar va kuryer biriktirish, kuryer sahifasi. Narx hisobi: `apps/orders/services.py`.

## 0. Qabul qilingan qarorlar

- **Bitta Django loyiha (modular monolit).** Har bir soha alohida `app`: o'z jadvallari va `services.py` interfeysi bor. Mikroservislar kerak emas. Kerak bo'lsa birinchi bo'lib bot va bildirishnomalar alohida ajratiladi.
- **Login maydoni universal:** email, username yoki telefon (+998…) qabul qilinadi. Buning uchun o'zimizning authentication backend yoziladi. Telefon raqam buyurtma berishda majburiy, ro'yxatdan o'tishda esa ixtiyoriy (Google, Apple yoki Telegram orqali kirganlarda u bo'lmasligi mumkin).
- **Real vaqt:** Django Channels + Redis (WebSocket). Buyurtma holati saytda shu orqali yangilanadi. Telegramga esa bot xabari yuboriladi.
- **Fon vazifalari:** Celery + Redis. Telegram xabarlari, keshbek hisoblash va to'lovlarni tekshirish shu orqali bajariladi, xato bo'lsa qayta urinadi.
- **API:** `/api/` uchun Django REST Framework. Alpine.js, Mini App va kuryer paneli shu API orqali ishlaydi. Narx **har doim serverda** qayta hisoblanadi.
- **Ma'lumotlar bazasi:** ishlab chiqishda SQLite, productionda PostgreSQL (`DATABASE_URL` orqali).
- **Ko'p tillilik (UZ / RU / EN):** interfeys matnlari Django i18n (`.po` fayllar) orqali, bazadagi matnlar esa **django-modeltranslation** orqali tarjima qilinadi (`name_uz`, `name_ru`, `name_en` ustunlari avtomatik yaratiladi). Asosiy til o'zbekcha, URL'da prefiksi yo'q; ruscha `/ru/`, inglizcha `/en/`.
- **Savatcha brauzerda saqlanadi** (Alpine store + localStorage), mehmonlar uchun ham. Qayta buyurtma berishda server faqat **hozirgi narxlar bilan tekshirilgan** pozitsiyalar ro'yxatini qaytaradi, ularni savatchaga brauzer qo'shadi.

## 1. Nima quryapmiz

Bir sahifali landing sayt orqali mijoz menyuni ko'radi, savatcha yig'adi, manzilini tanlaydi va naqd, Click yoki Payme bilan buyurtma beradi. So'ng buyurtma holatini jonli kuzatadi. Xuddi shu buyurtmani Telegram bot yoki Mini App orqali ham berish mumkin, chunki hammasi **bitta bazaga** yoziladi. Xodimlar (menejer, kuryer, super admin) rollariga qarab alohida panellarda ishlaydi, ularning har bir muhim harakati Audit Log'ga yoziladi.

**Rollar:** Mijoz · Kuryer · Menejer (operator) · Super Admin (boshliq).

## 2. Texnologiyalar

| Qatlam | Tanlov | Nima uchun |
|---|---|---|
| Frontend | Django shablonlari + Tailwind CSS + Alpine.js | Allaqachon ishlayapti; SPA'siz ham modal, filtr, savatcha sahifani yangilamasdan ishlaydi |
| Backend | Django 5 + DRF | Tayyor admin panel, Custom User, ORM; DRF esa ruxsatlar, throttling va serializerlarni beradi |
| Real vaqt | Django Channels + Redis | Buyurtma holati va menejer doskasi uchun WebSocket |
| Fon vazifalari | Celery + Redis | Telegram xabarlari, qayta urinishlar, rejali vazifalar |
| Ko'p tillilik | Django i18n + django-modeltranslation | Interfeys matnlari `.po` fayllarda; taom va Events matnlari bazada 3 tilda, admin'da tillar yonma-yon tahrirlanadi |
| Ijtimoiy login | django-allauth (Google, Apple) + Telegram Login Widget | Tayyor va xavfsiz OAuth; Telegram uchun imzo (hash) tekshiruvi |
| Bot | Aiogram 3 | Django ORM'ga `sync_to_async` orqali to'g'ridan-to'g'ri ulanadi |
| Xarita | Yandex Maps JS API (yoki Leaflet + OSM) | O'zbekistonda manzillar yaxshi qamrab olingan; masofa server tomonda hisoblanadi |
| Baza | PostgreSQL (prod), SQLite (dev) | `dj-database-url` allaqachon ulangan |
| Xavfsizlik | django-axes (login urinishlarini cheklash), CSRF, HTTPS | Parolni taxmin qilib topishdan himoya |
| Deploy | Docker Compose: nginx, web (Daphne/Uvicorn), worker, bot, postgres, redis | Bitta VPS'da hammasi ishga tushadi |

## 3. Tizim arxitekturasi

```mermaid
flowchart LR
  subgraph Clients[Mijozlar va xodimlar]
    WEB[Sayt<br/>Tailwind + Alpine.js]
    MINI[Telegram Mini App]
    TG[Telegram bot chati]
    STAFF[Menejer / Kuryer paneli]
    ADM[Django Admin<br/>Super Admin]
  end

  NGINX[Nginx<br/>HTTPS, static/media]

  subgraph Django[Django ASGI — Daphne/Uvicorn]
    HTTP[Views + DRF API]
    WS[Channels<br/>WebSocket consumers]
    SVC[services.py<br/>narx, buyurtma, bonus]
    AUD[Audit Log]
  end

  BOT[Aiogram 3 bot<br/>alohida jarayon]
  CEL[Celery worker]
  PG[(PostgreSQL)]
  RD[(Redis<br/>channel layer + broker)]
  PAY[Click / Payme]
  TGAPI[Telegram Bot API]
  OAUTH[Google / Apple OAuth]

  WEB & MINI & STAFF & ADM --> NGINX --> HTTP
  WEB & STAFF -. WebSocket .-> NGINX -.-> WS
  TG --> TGAPI --> BOT
  HTTP --> SVC --> PG
  BOT --> SVC
  SVC --> AUD --> PG
  SVC -- on_commit --> CEL
  CEL --> TGAPI
  CEL --> RD
  WS <--> RD
  PAY -- merchant callback --> HTTP
  HTTP --> OAUTH
```

Asosiy g'oya: **hamma yozuvlar `services.py` orqali o'tadi.** Saytdagi view, bot handleri va to'lov callback'i bir xil funksiyani chaqiradi (`create_order`, `set_status`, `assign_courier`). Shu sabab narx hisobi, audit va bildirishnomalar bir joyda bo'ladi. Buyurtma saqlangandan keyin (`transaction.on_commit`) Celery vazifasi Telegramga xabar yuboradi, Channels esa WebSocket orqali saytga yangilanishni yetkazadi.

## 4. Modullar (Django app'lar)

### Platforma (umumiy)

- **core** (bor): `SiteSettings` (ish vaqti, keshbek %, oshxona koordinatasi), `Event`, landing sahifa, `geo.py` (masofa hisoblash). ➕ `translation.py` (Event va SiteSettings matnlari 3 tilda), til almashtirish (`set_language`) va qotib turuvchi navbar shabloni.
- **accounts** (bor, kengaytiriladi): `User` + **`role`**, `Address`, `BonusTransaction`. Universal login backend, modal uchun JSON auth view'lar (login, signup, parolni tiklash), Google/Apple (allauth), Telegram Login. `permissions.py`: `RoleRequiredMixin`, DRF `IsManager`, `IsCourier`. Rolga qarab yo'naltirish (`redirect_by_role`).
- **audit** (yangi): `AuditLog` jadvali (faqat qo'shiladi, o'zgartirilmaydi). Joriy foydalanuvchi va IP'ni oladigan middleware, `log_action()` yordamchisi, admin'dagi o'zgarishlarni yozib boruvchi mixin.
- **notifications** (yangi): `telegram.py` (admin guruhiga va mijozga xabar matnlari, inline tugmalar), `tasks.py` (Celery). Sayt ham, bot ham shu moduldan foydalanadi.
- **payments** (bor, kengaytiriladi): `Payment` modeli + `click.py` (Prepare/Complete), `payme.py` (JSON-RPC: CheckPerformTransaction, CreateTransaction, PerformTransaction, CancelTransaction, CheckTransaction, GetStatement).

### Mahsulot modullari

- **catalog** (bor): `Category`, `Product` (`is_available` = stop-list), `ProductSize` (22/28/33), `Ingredient`. Menejer stop-list'ni faqat `is_available` maydoni orqali boshqaradi. ➕ `translation.py`: nom va tavsiflar 3 tilda.
- **orders** (bor, kengaytiriladi): `Order` + **`courier`**, `OrderItem`, `OrderStatusHistory`, `PromoCode`, `DeliveryTariff`. `services.py`: savatcha → buyurtma, yetkazish narxi, promokod, bonus, holat o'zgarishi, ➕ `build_reorder()` (qayta buyurtma). `consumers.py`: mijoz uchun `ws/orders/<public_id>/`, menejer uchun `ws/dashboard/`.
- **dashboard** (yangi): xodimlar uchun sahifalar.
  - Menejer: yangi buyurtmalar doskasi (Kanban: Qabul qilindi → Tayyorlanmoqda → Yo'lda → Yetkazildi), kuryer biriktirish, stop-list.
  - Kuryer: mobilga mos ro'yxat (faqat o'ziga biriktirilgan buyurtmalar, manzil, xaritaga havola, "Yetkazildi" tugmasi).
  - Super Admin: moliyaviy hisobotlar (kunlik tushum, to'lov usullari, top taomlar, promokod samaradorligi).
- **webapp** (yangi): Telegram Mini App sahifasi. Sayt menyusi va savatchasining yengil versiyasi. `initData` imzosi tekshiriladi va foydalanuvchi `telegram_id` orqali topiladi.
- **api** (yangi): DRF router (`/api/menu/`, `/api/cart/quote/`, `/api/orders/`, `/api/orders/<public_id>/reorder/`, `/api/addresses/`, `/api/delivery/quote/`, `/api/promo/check/`, `/api/staff/orders/`). Javoblar so'rovdagi tilda qaytadi (`Accept-Language` yoki URL prefiksi).

### Rollar va ruxsatlar (RBAC)

| Rol | Kirgandan keyin | Ruxsatlar | Ruxsat yo'q |
|---|---|---|---|
| Super Admin | Django admin (`DJANGO_ADMIN_URL`) va `/dashboard/reports/` | Hammasi: taom, narx, rasm, promokod, xodimlar, hisobotlar, Audit Log'ni ko'rish | Audit Log'ni o'zgartirish yoki o'chirish (hech kimga ruxsat yo'q) |
| Menejer | `/dashboard/orders/` | Buyurtmani qabul qilish, holatini o'zgartirish, bekor qilish (sababi bilan), kuryer biriktirish, stop-list | Narx, taom yaratish, xodimlar, hisobotlar |
| Kuryer | `/courier/` | O'z buyurtmalari va mijoz manzili/telefoni, "Yo'lda" va "Yetkazildi" | Boshqa buyurtmalar, menyu, admin |
| Mijoz | `/` (yoki kelgan sahifasiga) | Kabinet, buyurtmalar tarixi, manzillar, bonus balansi, jonli kuzatuv | Xodimlar sahifalari |

Ruxsatlar **backendda** tekshiriladi (mixin va DRF permission orqali); faqat tugmani yashirish yetarli emas. `is_staff=True` (Django admin'ga kirish) faqat Super Admin'da bo'ladi.

## 5. Ma'lumotlar bazasi sxemasi

Belgilar: ✅ bor · ➕ yangi jadval · ✏️ mavjud jadvalga yangi maydon.

```mermaid
erDiagram
  USER ||--o{ ADDRESS : "saqlaydi"
  USER ||--o{ BONUS_TRANSACTION : "bonus tarixi"
  USER ||--o{ ORDER : "buyurtma beradi"
  USER ||--o{ ORDER : "kuryer sifatida yetkazadi"
  USER ||--o| COURIER_PROFILE : "kuryer bo'lsa"
  USER ||--o{ SOCIAL_ACCOUNT : "Google/Apple"
  USER ||--o{ AUDIT_LOG : "harakat qiladi"
  CATEGORY ||--o{ PRODUCT : ""
  PRODUCT ||--o{ PRODUCT_SIZE : "22/28/33"
  PRODUCT }o--o{ INGREDIENT : "qo'shsa bo'ladi"
  ORDER ||--|{ ORDER_ITEM : ""
  ORDER ||--o{ ORDER_STATUS_HISTORY : ""
  ORDER ||--o{ PAYMENT : ""
  ORDER }o--o| PROMO_CODE : ""
  ORDER_ITEM }o--o| PRODUCT : "snapshot"

  USER {
    bigint id PK
    string username UK
    string email UK
    string phone UK "nullable"
    string role "customer|courier|manager|super_admin"
    bigint telegram_id UK
    decimal bonus_balance
  }
  ORDER {
    uuid public_id UK
    string status
    string source "website|bot|webapp"
    bigint courier_id FK
    decimal subtotal
    decimal delivery_price
    decimal discount
    decimal bonus_used
    decimal total
    string payment_method
    string payment_status
  }
  AUDIT_LOG {
    bigint id PK
    bigint actor_id FK
    string action
    string object_type
    string object_id
    json changes
    string ip
    datetime created_at
  }
```

### Jadvallar

**accounts**

| Jadval | Holat | Asosiy maydonlar |
|---|---|---|
| `accounts_user` | ✏️ | `username` (unique), `email` (unique, ixtiyoriy), `phone` (unique, **nullable** bo'ladi), ✏️ `role`, `telegram_id`, `telegram_username`, `language` (✅ bor: sayt, bot va xabarlar tili), `bonus_balance`, `birth_date`, `is_staff`, `is_active` |
| `accounts_address` | ✅ | `user`, `title`, `address_text`, `latitude`, `longitude`, `entrance`, `floor`, `apartment`, `comment`, `is_default` |
| `accounts_bonustransaction` | ✅ | `user`, `order`, `type` (earn/spend/refund/manual), `amount`, `comment` |
| `accounts_courierprofile` | ➕ | `user` (1:1), `vehicle` (piyoda/velo/avto), `is_on_shift`, `phone_work` |
| `socialaccount_*` | ➕ | allauth jadvallari (Google, Apple hisoblari) |

**catalog**: `catalog_category`, `catalog_product` (`is_available` = stop-list), `catalog_productsize`, `catalog_ingredient`, `catalog_product_allowed_ingredients`, `catalog_product_extra_categories` ✅. Tarjima uchun ✏️ ustunlar quyidagi jadvalda.

**Tarjima ustunlari (django-modeltranslation)** ✏️

Har bir tarjima qilinadigan maydon uchun `_uz`, `_ru`, `_en` ustunlari qo'shiladi. Masalan, `catalog_product.name` → `name_uz`, `name_ru`, `name_en`. Kodda oddiy `product.name` yoziladi, u tanlangan tildagi qiymatni qaytaradi. Tarjima bo'sh bo'lsa, zaxira tartibi: **uz → ru → en**.

| Jadval | Tarjima qilinadigan maydonlar |
|---|---|
| `catalog_category` | `name` |
| `catalog_product` | `name`, `description` |
| `catalog_ingredient` | `name` |
| `catalog_productsize` | `label` (pitsa bo'lmagan o'lchamlar: "Standart", "0.5 L") |
| `core_event` | `title`, `short_text`, `description` |
| `core_sitesettings` | `address` |
| `orders_promocode` | `description` |

`slug`, narx, rasm va boshqa tilga bog'liq bo'lmagan maydonlar bitta bo'lib qoladi.

**orders**

| Jadval | Holat | Asosiy maydonlar |
|---|---|---|
| `orders_order` | ✏️ | ✏️ `courier` (FK User, role=courier), ✏️ `assigned_at`, ✏️ `delivered_at`, ✏️ `cancel_reason`; `status` ga **Bekor qilindi** holati qo'shiladi. Qolganlari bor: narx snapshotlari, manzil, `source`, `payment_*`, `telegram_chat_id`, `admin_message_id` |
| `orders_order` (qo'shimcha) | ✏️ | `language` (uz/ru/en: mijozga xabarlar shu tilda boradi), `reordered_from` (FK Order, nullable: qaysi buyurtmadan qayta berilgani, statistika uchun) |
| `orders_orderitem` | ✏️ | `product_name`, `size_label`, `base_price`, `extras_price`, `quantity` (buyurtma paytidagi holat saqlanadi). Qayta buyurtma uchun: ✏️ `size` (FK ProductSize, `SET_NULL`), `extras` JSON ichida endi ID ham saqlanadi: `[{"id": 3, "name": "Cheese", "price": 8000}]` |
| `orders_orderstatushistory` | ✅ | `old_status`, `new_status`, `changed_by`, `note`, `created_at` |
| `orders_promocode` | ✅ | foiz / summa / bepul yetkazish, limitlar, muddat |
| `orders_deliverytariff` | ✅ | `max_distance_km`, `price`, `estimated_minutes` |

**payments**: `payments_payment` ✅ (Click va Payme maydonlari bilan).

**core**: `core_sitesettings` ✅, `core_event` ✅.

**audit**

| Jadval | Holat | Asosiy maydonlar |
|---|---|---|
| `audit_auditlog` | ➕ | `actor` (FK User), `actor_role` (o'sha paytdagi rol), `action` (create/update/delete/status_change/stop_list/login/login_failed/cancel), `object_type`, `object_id`, `object_repr`, `changes` (JSON: `{"price": [79000, 85000]}`), `ip`, `user_agent`, `created_at` |

Audit Log'ga yoziladigan harakatlar: narx o'zgarishi, taom va promokod yaratish yoki o'chirish, stop-list, buyurtma holati va bekor qilinishi, kuryer biriktirish, xodim yaratish va rol o'zgarishi, xodimlarning kirishi.

## 6. Asosiy jarayonlar

### 6.1. Buyurtma berish va jonli kuzatuv

```mermaid
sequenceDiagram
  participant M as Mijoz (sayt/Mini App)
  participant API as Django API
  participant S as orders.services
  participant DB as PostgreSQL
  participant C as Celery
  participant TG as Telegram
  participant MG as Menejer paneli
  participant K as Kuryer

  M->>API: POST /api/delivery/quote (lat, lng)
  API-->>M: masofa, yetkazish narxi, taxminiy vaqt
  M->>API: POST /api/orders (savatcha, manzil, promokod, bonus, to'lov)
  API->>S: create_order()
  S->>DB: narxlarni bazadan qayta hisoblash, stop-list va ish vaqtini tekshirish, saqlash
  S-->>C: on_commit → notify_new_order
  C->>TG: Adminlar guruhiga: taomlar, summa, manzil, telefon + tugmalar
  S-->>MG: WebSocket: yangi buyurtma
  API-->>M: public_id → /orders/<id>/ kuzatuv sahifasi
  MG->>S: set_status("Tayyorlanmoqda"), assign_courier()
  S-->>M: WebSocket: holat yangilandi
  S-->>C: notify_status → TG: mijozga xabar
  K->>S: set_status("Yetkazildi")
  S->>DB: keshbek hisoblash (BonusTransaction)
  S-->>M: WebSocket + Telegram: "Yetkazildi"
```

### 6.2. Kirish va rolga qarab yo'naltirish

1. "Log in" bosiladi va Alpine modal ochiladi (Login ↔ Sign up ↔ Forgot password, sahifa yangilanmaydi).
2. `POST /auth/login/` ga `identifier` + `password` + `remember` yuboriladi. Backend `identifier` ni email, telefon yoki username sifatida tanib oladi.
3. "Meni eslab qol" belgilanmasa sessiya brauzer yopilganda tugaydi, belgilansa 30 kun saqlanadi.
4. Javobda `{"redirect": "/dashboard/orders/"}` keladi (rolga qarab), modal yopiladi va o'sha sahifaga o'tiladi.
5. Google va Apple orqali kirishda allauth'ning callback'i keyin xuddi shu `redirect_by_role` ga yo'naltiradi. Telegram'da Login Widget imzosi `TELEGRAM_BOT_TOKEN` orqali tekshiriladi.
6. Parolni tiklash email orqali bo'ladi (Django'ning `PasswordResetView`, token havola bilan). Email'i yo'q foydalanuvchilar uchun Telegram orqali kod yuborish keyinchalik qo'shiladi.

### 6.3. Telegram bot va Mini App

- Bot **alohida jarayon** (`python -m bot`), lekin `django.setup()` qilib bir xil modellar va `services.py` dan foydalanadi.
- `/start` bosilganda foydalanuvchi `telegram_id` bo'yicha topiladi yoki yaratiladi. Telefon "Kontaktni ulashish" tugmasi orqali olinadi.
- Menyu bot ichida (kategoriya → taom → o'lcham → savatcha) yoki **Mini App** tugmasi orqali ochiladi (`WEBAPP_URL`, HTTPS majburiy).
- Admin guruhidagi xabarda inline tugmalar bo'ladi: "Qabul qilish", "Tayyorlanmoqda", "Bekor qilish". Ularni faqat roli menejer yoki super admin bo'lgan foydalanuvchilar bosa oladi (tekshiruv `telegram_id` orqali), har bosish Audit Log'ga yoziladi.
- Holat o'zgarganda mijozga xabar boradi, admin guruhidagi xabar esa `admin_message_id` orqali tahrirlanadi.
- Ishlab chiqishda polling, productionda webhook ishlatiladi.

### 6.4. Qotib turuvchi navbar (sticky + glassmorphism)

**Tuzilma:**
- Ish vaqti yozilgan ingichka yuqori qator oddiy oqimda qoladi va skroll bilan birga ketadi.
- Asosiy navigatsiya qatori `position: sticky; top: 0` bo'ladi. Unda: logo, Home / Menu / Events / About us, **til tanlash**, Log in (yoki foydalanuvchi menyusi), savatcha.
- Mobilda havolalar hamburger menyuga o'tadi. Til tanlash va savatcha esa qatorda ko'rinib turadi.

**Holatlar:**

| Holat | Ko'rinishi |
|---|---|
| Sahifa tepasida | Foni shaffof, dizayndagidek |
| Skroll qilinganda (~10px dan keyin) | Yarim shaffof to'q jigarrang fon (`bg-coffee-900/70`), `backdrop-blur`, pastida ingichka chiziq va soya; balandligi biroz kichrayadi |

**Qanday ishlaydi:**
- Navbar ustidagi ko'rinmas "belgi" elementini `IntersectionObserver` kuzatadi. Belgi ekrandan chiqsa, Alpine'dagi `scrolled = true` bo'ladi va klasslar almashadi. Har bir `scroll` hodisasida hisoblash yo'q, shuning uchun sahifa sekinlashmaydi.
- `backdrop-filter` qo'llab-quvvatlanmaydigan brauzerlarda (`@supports` orqali tekshiriladi) fon yarim shaffof emas, to'liq to'q rangda bo'ladi, matn baribir aniq o'qiladi. Safari uchun `-webkit-backdrop-filter` ham yoziladi.
- Bo'limlarga silliq o'tganda sarlavha navbar ostida qolmasligi uchun `section[id] { scroll-margin-top }` navbar balandligiga tenglashtiriladi.
- Qatlamlar tartibi (z-index): sahifa < navbar (40) < mobil menyu va foydalanuvchi menyusi (50) < savatcha (80) < video (100) va Log in modal (95). Modal ochilganda navbar uning ostida qoladi.
- `prefers-reduced-motion` yoqilgan bo'lsa, o'tish animatsiyalari o'chiriladi.
- Bu faqat frontend o'zgarishi (`partials/navbar.html` va `static/js/app.js` dagi `navbar` komponenti), backend va bazaga ta'sir qilmaydi.

### 6.5. Ko'p tillilik (UZ / RU / EN)

**Uch qatlam tarjima qilinadi:**

| Nima | Qayerda saqlanadi | Vosita |
|---|---|---|
| Shablon va Python'dagi matnlar ("Menu", "Order Now", xato xabarlari) | `locale/<til>/LC_MESSAGES/django.po` | `{% translate %}`, `gettext_lazy`, `makemessages` / `compilemessages` |
| JavaScript'dagi matnlar (toast, savatcha, Log in modali) | O'sha `.po` fayllar (`djangojs` domeni) | Django `JavaScriptCatalog` view: `gettext("Added to cart")` |
| Bazadagi matnlar (taom nomi, tarkibi, Events) | `name_uz`, `name_ru`, `name_en` ustunlari | django-modeltranslation; admin'da har bir til alohida tabda |

**Tilni aniqlash tartibi** (Django `LocaleMiddleware`):
1. URL prefiksi: `/ru/...`, `/en/...`. Prefiks bo'lmasa, o'zbekcha (`i18n_patterns`, `prefix_default_language=False`).
2. `django_language` cookie (til tanlash tugmasi qo'yadi).
3. Kirgan foydalanuvchining `user.language` maydoni (kirganda cookie shu bilan sinxronlanadi).
4. Brauzerning `Accept-Language` sarlavhasi.
5. Hech biri bo'lmasa, o'zbekcha.

**Til tanlash tugmasi (Language Switcher):**
- Navbar'da `UZ / RU / EN` ochiladigan ro'yxat sifatida joylashadi.
- Tanlanganda Django'ning `set_language` view'iga POST yuboriladi. U cookie'ni yangilaydi va **o'sha sahifaning** shu tildagi manziliga qaytaradi (`/ru/#menu`).
- Kirgan foydalanuvchida tanlov `user.language` ga ham yoziladi, shunda bot va xabarlar ham shu tilda boradi.

**Qo'shimcha qoidalar:**
- `<html lang>` va `hreflang` teglari har bir tilga qo'yiladi (SEO uchun).
- Narx formati barcha tillarda bir xil: `79 000 so'm` (ruschada `сум`, inglizchada `UZS`).
- Buyurtma qaysi tilda berilgan bo'lsa, `Order.language` ga yoziladi. Mijozga keladigan Telegram xabarlari shu tilda boradi. Adminlar guruhiga esa doim o'zbekcha.
- **Bot:** Aiogram'ning `I18nMiddleware` (gettext) orqali, o'z `bot/locales/` papkasi bilan. Bazadagi matnlar `translation.override(user.language)` ichida olinadi. Mini App tilni Telegram'ning `language_code` dan oladi.
- Tarjima bo'sh qolgan bo'lsa, sayt bo'sh joy ko'rsatmaydi: zaxira tilidagi matn chiqadi (uz → ru → en).

### 6.6. Qayta buyurtma berish (one-click reorder)

```mermaid
sequenceDiagram
  participant M as Mijoz (kabinet)
  participant API as Reorder API
  participant S as orders.services.build_reorder
  participant DB as PostgreSQL
  participant C as Alpine savatcha (localStorage)

  M->>API: "Qayta buyurtma berish" bosildi
  API->>API: Faqat buyurtma egasi (yoki 403)
  API->>S: build_reorder(order)
  S->>DB: Har bir OrderItem uchun hozirgi Product, ProductSize, Ingredient
  S-->>API: items (hozirgi narxlar), unavailable, changed
  API-->>C: JSON
  C->>C: Mavjudlarini savatchaga qo'shish (bir xil pozitsiyalar soni qo'shiladi, maks. 50)
  C-->>M: Savatcha ochiladi + ogohlantirish (agar bor bo'lsa)
```

**`build_reorder()` qanday tekshiradi:**

| Holat | Natija |
|---|---|
| Taom mavjud, o'lchami mavjud | Savatchaga qo'shiladi, **hozirgi narx** bilan |
| Taom stop-listda (`is_available=False`) | Qo'shilmaydi, "Vaqtincha tugagan" ro'yxatiga tushadi |
| Taom o'chirilgan yoki saytdan yashirilgan | Qo'shilmaydi, "Menyuda endi yo'q" ro'yxatiga tushadi |
| O'sha o'lcham olib tashlangan | Qo'shilmaydi, sababi yoziladi (boshqa o'lcham avtomatik tanlanmaydi, mijoz o'zi tanlaydi) |
| Qo'shimcha masalliq tugagan | Taom masalliqsiz qo'shiladi va bu haqida ogohlantiriladi |
| Narx o'zgargan | Qo'shiladi, "Narx o'zgardi: 79 000 → 85 000" deb ko'rsatiladi |

**API javobi (taxminiy shakli):**

```text
{
  "items":       [{ productId, sizeId, ingredientIds, name, sizeLabel, unitPrice, qty, image }],
  "unavailable": [{ name: "Venecia 28 sm", reason: "stop_list" }],
  "changed":     [{ name: "Italian 33 sm", oldPrice: 79000, newPrice: 85000 }]
}
```

**Mijozga ko'rinishi:**
- Hammasi qo'shilsa: savatcha ochiladi va "3 ta taom savatchaga qo'shildi" degan toast chiqadi.
- Ba'zilari qo'shilmasa: savatcha tepasida sariq ogohlantirish bloki: "Venecia (28 sm) vaqtincha tugagan, qolgan 2 ta taom qo'shildi".
- Hech biri mavjud bo'lmasa: savatcha ochilmaydi, faqat ogohlantirish va "Menyuga o'tish" tugmasi.
- Pitseriya yopiq bo'lsa ham taomlar savatchaga qo'shiladi, lekin checkout'da "Hozir yopiqmiz, 10:00 da ochilamiz" deb ko'rsatiladi.

**Qo'shimcha qoidalar:**
- Narx va mavjudlik **serverda** tekshiriladi. Checkout paytida esa yana bir bor qayta hisoblanadi, chunki savatcha brauzerda turganda stop-list o'zgarishi mumkin.
- Qayta berilgan buyurtma saqlanganda `reordered_from` ga eski buyurtma yoziladi (Super Admin hisobotida "qaytgan mijozlar" statistikasi uchun).
- **Bot:** buyurtmalar tarixida har bir buyurtma ostida "🔁 Qayta buyurtma" tugmasi bo'ladi. U xuddi shu `build_reorder()` ni chaqiradi, natijani bot savatchasiga qo'shadi va tugagan taomlar haqida yozadi.
- Bekor qilingan buyurtmalarda ham tugma bo'ladi. Pozitsiyalarni aniq tiklab bo'lmaydigan eski buyurtmalarda (`size` maydoni qo'shilishidan oldingilar) tugma ko'rsatilmaydi.

## 7. Papkalar tuzilmasi

```text
pizzashop/
├── manage.py
├── requirements.txt
├── .env.example
├── docker-compose.yml          ➕ nginx, web, worker, bot, postgres, redis
├── docs/
│   └── ARCHITECTURE.md         ← shu hujjat
├── config/
│   ├── settings.py             (keyinchalik base/dev/prod ga bo'linadi)
│   ├── urls.py
│   ├── asgi.py                 ✏️ HTTP + WebSocket routing (Channels)
│   ├── celery.py               ➕
│   └── wsgi.py
├── apps/
│   ├── core/                   ✅ SiteSettings, Event, landing, geo.py; ➕ translation.py
│   ├── accounts/               ✏️ User.role, auth_backends.py, permissions.py,
│   │                              views (modal JSON auth), redirects.py, telegram_login.py
│   ├── catalog/                ✅ menyu, stop-list; ➕ translation.py
│   ├── orders/                 ✏️ services.py (+ build_reorder), consumers.py, routing.py,
│   │                              views (checkout, tracking, reorder); ➕ translation.py
│   ├── payments/               ✏️ click.py, payme.py, views.py (merchant endpoint'lar)
│   ├── audit/                  ➕ AuditLog, middleware.py, mixins.py
│   ├── notifications/          ➕ telegram.py, tasks.py
│   ├── dashboard/              ➕ manager/, courier/, reports/ view'lari
│   ├── webapp/                 ➕ Telegram Mini App (initData tekshiruvi)
│   └── api/                    ➕ DRF serializers, views, urls
├── locale/                     ➕ uz/, ru/, en/ → LC_MESSAGES/django.po va djangojs.po
├── bot/
│   ├── __main__.py             ➕ ishga tushirish (polling/webhook)
│   ├── locales/                ➕ bot matnlari tarjimasi (uz, ru, en)
│   ├── handlers/               start, menu, cart, order, status, reorder, language, admin_callbacks
│   ├── keyboards/              reply va inline tugmalar
│   ├── middlewares/            foydalanuvchini bazadan olish, til
│   └── services.py             ORM chaqiruvlari (sync_to_async)
├── templates/
│   ├── base.html
│   ├── core/home.html
│   ├── partials/               ✅ auth_modal.html (demo); ✏️ navbar.html (sticky + til tanlash),
│   │                              ➕ language_switcher.html, reorder_notice.html
│   ├── accounts/               kabinet, buyurtmalar tarixi, manzillar, parolni tiklash
│   ├── orders/                 checkout, tracking
│   ├── dashboard/              manager_board, courier_list, reports
│   └── webapp/                 Mini App
├── static/                     css/, js/ (Alpine komponentlari), img/
├── media/                      admin yuklagan rasmlar
└── tools/                      yordamchi skriptlar
```

## 8. Bosqichlar (roadmap)

### 1-bosqich — Poydevor ✅ (tayyor)
Modellar, landing sahifa (filtr, savatcha, video pleyer, ish vaqti), demo ma'lumotlar. (Django admin ro'yxatdan o'tkazilmagan ekan, u 2-bosqichda qo'shildi.)

### 2-bosqich — Navbar, ko'p tillilik, autentifikatsiya va rollar ✅ (tayyor)
- Qotib turuvchi navbar (sticky + glassmorphism) va til tanlash tugmasi.
- i18n poydevori: `LocaleMiddleware`, `i18n_patterns`, django-modeltranslation, mavjud shablon va JS matnlarini `{% translate %}` / `gettext` ga o'tkazish, demo menyuni 3 tilga tarjima qilish.
- `User.role`, universal login backend, Log in / Sign up / Forgot password modali (demo tayyor, backendga ulanadi), "Meni eslab qol", rolga qarab yo'naltirish, `audit` app, django-axes.

Ko'p tillilik shu bosqichda qilinadi, chunki keyingi har bir yangi sahifa boshidanoq tarjima teglari bilan yoziladi. Keyinroq qo'shilsa, hamma shablonni qayta ko'rib chiqishga to'g'ri keladi.
**Natija:** sayt 3 tilda ishlaydi, to'rt xil rol bilan kirish mumkin, har biri o'z sahifasiga tushadi.

### 3-bosqich — Checkout va mijoz kabineti
Xaritadan manzil tanlash, yetkazish narxini hisoblash, promokod, bonus bilan to'lash, naqd to'lov, buyurtmalar tarixi, **qayta buyurtma berish** (`build_reorder` + ogohlantirishlar), saqlangan manzillar, bonus tarixi.
**Natija:** saytdan haqiqiy buyurtma berish va eski buyurtmani bir bosishda takrorlash mumkin.

### 3–5-bosqichlar ✅ (tayyor; Celery o'rniga scheduler — yuqoridagi "Hozirgi holat" jadvali)

### 4-bosqich — Xodimlar paneli va jonli kuzatuv
Channels + Redis, menejer doskasi, stop-list, kuryer paneli, kuzatuv sahifasi (WebSocket), Celery.
**Natija:** buyurtma qabul qilinishidan yetkazilishigacha butun jarayon tizim ichida yuradi.

### 5-bosqich — Telegram bot va Mini App
Bot menyusi va buyurtma, Mini App, admin guruhiga xabarlar va inline tugmalar, mijozga holat haqida xabarlar (mijoz tilida), botda til tanlash va qayta buyurtma tugmasi, Telegram Login.
**Natija:** bot va sayt bitta baza bilan to'liq sinxron ishlaydi.

### 6-bosqich — To'lovlar, hisobotlar, production (qisman: hisobotlar, PostgreSQL, Docker, HTTPS, backup, monitoring, CI tayyor; Click/Payme va Apple login — yo'q)
Click va Payme (avval test rejimida), Super Admin hisobotlari, Google va Apple login, PostgreSQL, Docker Compose, HTTPS, zaxira nusxa (backup).
**Natija:** sayt ishga tushirishga tayyor.

## 9. Tayyorini olish yoki o'zimiz yozish

| Nima | Qaror | Izoh |
|---|---|---|
| Admin panel, Custom User, parolni tiklash | Django'dagi tayyori | Xavfsiz va sinovdan o'tgan |
| Google / Apple login | django-allauth | **Apple** uchun pullik Apple Developer hisobi (yiliga $99) va HTTPS domen kerak |
| Telegram login | O'zimiz yozamiz (hash tekshiruvi, ~30 qator) | Rasmiy algoritm oddiy |
| Xarita | Yandex Maps API yoki Leaflet + OSM | Masofani o'zimiz hisoblaymiz (to'g'ri chiziq × 1.3 koeffitsiyent), keyinroq marshrut API'si |
| Click / Payme | Merchant API'ni o'zimiz yozamiz | Ulanish uchun yuridik shaxs (MChJ/YaTT) va merchant shartnoma kerak; test muhitida oldindan sinash mumkin |
| Tarjima mexanizmi | Django i18n + django-modeltranslation | Tarjima matnlarini esa o'zimiz yozamiz (yoki tarjimonga `.po` fayl beriladi). Windows'da `makemessages` uchun GNU gettext o'rnatilishi kerak |
| Email (parolni tiklash) | SMTP xizmati (Gmail SMTP, Brevo va h.k.) | O'z pochta serverimiz kerak emas |
| Buyurtma, narx, bonus, rollar, audit | O'zimiz yozamiz | Bu loyihaning asosiy biznes mantig'i |

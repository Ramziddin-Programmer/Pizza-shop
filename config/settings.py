"""PizzaShop — Django sozlamalari."""
import os
import sys
from pathlib import Path
from urllib.parse import urlparse

import dj_database_url
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def env_bool(name, default=False):
    return os.getenv(name, str(default)).lower() in ("1", "true", "yes")


# Xavfsiz standart: .env unutilsa sayt DEBUG rejimida va ma'lum kalit bilan ochilib qolmaydi.
# Lokal ishlab chiqishda .env da DJANGO_DEBUG=True yozilgan bo'ladi (.env.example).
DEBUG = env_bool("DJANGO_DEBUG", False)
SECRET_KEY = os.getenv("DJANGO_SECRET_KEY") or ("dev-only-insecure-key" if DEBUG else "")
if not SECRET_KEY:
    from django.core.exceptions import ImproperlyConfigured

    raise ImproperlyConfigured("DJANGO_SECRET_KEY o'rnatilmagan (.env). Productionda uzun tasodifiy kalit kerak.")
ALLOWED_HOSTS = [h.strip() for h in os.getenv("DJANGO_ALLOWED_HOSTS", "127.0.0.1,localhost").split(",") if h.strip()]
# Telegram Web App domeni (production) avtomatik ruxsat etiladi — .env da bitta joyni o'zgartirish kifoya
_webapp_host = urlparse(os.getenv("WEBAPP_URL", "")).hostname
if _webapp_host and _webapp_host not in ALLOWED_HOSTS and _webapp_host != "example.com":
    ALLOWED_HOSTS.append(_webapp_host)
# Lokal ishlab chiqish: Cloudflare Tunnel / ngrok har safar yangi domen beradi — har qanday domen ruxsat.
# Productionda (DEBUG=False) faqat aniq domenlar: "*" Host sarlavhasini soxtalashtirishga (parol tiklash havolasi) yo'l ochadi.
if DEBUG:
    ALLOWED_HOSTS = ["*"]
elif "*" in ALLOWED_HOSTS:
    # .env da DJANGO_ALLOWED_HOSTS=* qolib ketgan bo'lsa ham productionda hamma domen ochilib qolmasin
    ALLOWED_HOSTS = [h for h in ALLOWED_HOSTS if h != "*"] or ["127.0.0.1", "localhost"]

# Django admin manzili: standart /admin/ emas (botlar avval shuni sinaydi). .env → DJANGO_ADMIN_URL, masalan
# "pz-boshqaruv-7f3a9c" — tasodifiy qism qo'shing va hech qayerda (robots.txt, menyu) oshkor qilmang.
ADMIN_URL = (os.getenv("DJANGO_ADMIN_URL", "").strip().strip("/") or "boshqaruv") + "/"
# Media (/media/) fayllarini Django o'zi beradimi. Productionda — YO'Q: Caddy / nginx beradi (deploy/Caddyfile).
# Faqat bitta kompyuterda Cloudflare tunnel orqali ishlatishda (tools/start_all.ps1) va DEBUG da yoqiladi.
SERVE_MEDIA = DEBUG or env_bool("SERVE_MEDIA", False)

CSRF_TRUSTED_ORIGINS = [f"https://{h}" for h in ALLOWED_HOSTS if h not in ("127.0.0.1", "localhost", "*")]
if _webapp_host and _webapp_host != "example.com":
    CSRF_TRUSTED_ORIGINS.append(f"https://{_webapp_host}")
if DEBUG:
    CSRF_TRUSTED_ORIGINS += [
        "https://*.trycloudflare.com",
        "https://*.ngrok-free.app",
        "https://*.ngrok-free.dev",
        "https://*.ngrok.io",
    ]

INSTALLED_APPS = [
    # daphne birinchi: `runserver` ASGI (WebSocket) rejimida ishlaydi
    "daphne",
    # modeltranslation admin'dan OLDIN turishi shart
    "modeltranslation",
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.sitemaps",
    # Tashqi paketlar
    "axes",
    "channels",
    # Loyiha ilovalari
    "apps.core",
    "apps.accounts",
    "apps.catalog",
    "apps.orders",
    "apps.payments",
    "apps.audit",
    "apps.branches",
    "apps.dashboard",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.locale.LocaleMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    # Vaqtinchalik parol bilan kirgan xodim yangi shaxsiy parol o'rnatmaguncha boshqa sahifaga o'tolmaydi
    "apps.accounts.middleware.ForcePasswordChangeMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    # XFrameOptions'dan KEYIN: sahifalarni faqat o'zimiz va Telegram (web.telegram.org) iframe'ga olishi mumkin
    "apps.core.middleware.TelegramFrameMiddleware",
    "apps.core.middleware.ReferralMiddleware",
    # Kirgan foydalanuvchining sahifalari (shaxsiy ma'lumot) keshlanmaydi — service worker ham saqlamaydi
    "apps.core.middleware.PrivatePageCacheMiddleware",
    "apps.accounts.middleware.UserLanguageMiddleware",
    "apps.audit.middleware.AuditContextMiddleware",
    # Axes oxirida turadi: bloklangan foydalanuvchiga 429 javob qaytaradi
    "axes.middleware.AxesMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "apps.core.context_processors.site",
                "apps.core.context_processors.asset_version",
                "apps.core.context_processors.i18n_links",
                "apps.core.context_processors.checkout",
                "apps.core.context_processors.active_orders",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

# Ma'lumotlar bazasi: lokal — SQLite (hech narsa o'rnatmasdan), server — PostgreSQL (DATABASE_URL).
#   DATABASE_URL=postgres://user:parol@host:5432/pizzashop
# Bitta baza: buyurtma, bonus balansi va foydalanuvchi bitta tranzaksiyada (to'liq atomar) yoziladi.
# Eski ikki bazali lokal o'rnatma (auth_secure.sqlite3): python manage.py merge_auth_db
# .env dagi bo'sh "DATABASE_URL=" ham SQLite degani (dj-database-url 3.x bo'sh qatorni "baza yo'q" deb tushunadi).
DB_CONN_MAX_AGE = int(os.getenv("DB_CONN_MAX_AGE", "60"))


def database(env_name: str, sqlite_file: str) -> dict:
    url = os.getenv(env_name, "").strip()
    if not url:
        cfg = dj_database_url.parse(f"sqlite:///{BASE_DIR / sqlite_file}")
        # Sayt, bot va scheduler bir vaqtda yozadi — "database is locked" bo'lmasligi uchun kutish
        cfg["OPTIONS"] = {"timeout": 20}
        return cfg
    cfg = dj_database_url.parse(
        url,
        conn_max_age=DB_CONN_MAX_AGE,
        conn_health_checks=True,  # uzilgan ulanish (Postgres qayta ishga tushdi) — avtomatik qayta ulanadi
        ssl_require=env_bool("DB_SSL_REQUIRE", False),  # boshqariladigan Postgres (DigitalOcean, Neon...) uchun
    )
    if cfg["ENGINE"].endswith("postgresql"):
        cfg.setdefault("OPTIONS", {})["connect_timeout"] = 10
    return cfg


DATABASES = {
    "default": database("DATABASE_URL", "db.sqlite3"),
}

# Parollar faqat xesh ko'rinishida: Argon2 (asosiy), eski PBKDF2 xeshlar keyingi kirishda avtomatik Argon2 ga o'tadi.
# Hech kim (Super Admin ham) parolni ko'ra olmaydi — faqat "Parolni tiklash" (bir martalik vaqtinchalik parol).
PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2SHA1PasswordHasher",
]
try:
    import argon2  # noqa: F401
except ImportError:  # pragma: no cover — requirements.txt da bor
    PASSWORD_HASHERS = PASSWORD_HASHERS[1:]
if len(sys.argv) > 1 and sys.argv[1] == "test":
    # Testlar tez ishlashi uchun (xavfsizlikka ta'sir qilmaydi — faqat test bazasi)
    PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]

AUTH_USER_MODEL = "accounts.User"
# Alohida login sahifasi yo'q: bosh sahifadagi modal ochiladi (/#login), ?next= saqlanadi
LOGIN_URL = "/#login"
LOGOUT_REDIRECT_URL = "/"

AUTHENTICATION_BACKENDS = [
    # Axes birinchi: urinishlar sonini sanaydi va bloklaydi
    "axes.backends.AxesStandaloneBackend",
    # Email, username yoki telefon bilan kirish
    "apps.accounts.backends.IdentifierBackend",
]

# "Meni eslab qol" belgilansa — 30 kun, aks holda brauzer yopilguncha (views.login_view).
# Xodimlar sessiyasi qisqaroq: STAFF_SESSION_AGE (12 soat), har kirishda sessiya kaliti yangilanadi.
SESSION_COOKIE_AGE = 60 * 60 * 24 * 30
STAFF_SESSION_AGE = 60 * 60 * 12
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_NAME = "pz_session"
CSRF_COOKIE_SAMESITE = "Lax"
# Kuryer GPS: shuncha soniyadan eski joylashuv "o'chiq" hisoblanadi (buyurtma biriktirilmaydi)
COURIER_GPS_FRESH_SECONDS = 120
# Avtomatik biriktirish: Online kuryerning GPS i shu soniyadan eski bo'lmasa — "bo'sh" hisoblanadi (eng yaqini tanlanadi).
# Telegram lokatsiyasi (oddiy yoki jonli, kuryer bir joyda tursa) kam yangilanadi — 120 s juda qattiq edi.
COURIER_ASSIGN_GPS_MAX_AGE_SECONDS = int(os.getenv("COURIER_ASSIGN_GPS_MAX_AGE_SECONDS", "900"))
# Oldindan berilgan yetkazish buyurtmasiga kuryer kelish vaqtidan shuncha daqiqa oldin biriktiriladi (scheduler)
PREORDER_COURIER_LEAD_MINUTES = int(os.getenv("PREORDER_COURIER_LEAD_MINUTES", "45"))
# Kuryer biriktirilgan buyurtmani shuncha daqiqada "Qabul qilaman" bilan tasdiqlamasa — keyingi bo'sh kuryerga o'tadi
COURIER_ACCEPT_TIMEOUT_MINUTES = int(os.getenv("COURIER_ACCEPT_TIMEOUT_MINUTES", "3"))
# Yetkazish kodi: kuryer "Yetkazib berildi" uchun mijozdan 4 xonali kodni so'rab kiritadi
DELIVERY_CODE_REQUIRED = env_bool("DELIVERY_CODE_REQUIRED", True)
DELIVERY_CODE_MAX_ATTEMPTS = 5
# "Yetkazildi" bosilganda kuryer manzildan shuncha metrdan uzoq bo'lsa — Audit Log + menejerga ogohlantirish
DELIVERY_MAX_DISTANCE_M = int(os.getenv("DELIVERY_MAX_DISTANCE_M", "300"))
# Bitta kuryerga bir yo'nalishdagi nechta buyurtma birga beriladi (1 — o'chiq) va manzillar orasidagi masofa (km)
COURIER_BATCH_MAX = int(os.getenv("COURIER_BATCH_MAX", "2"))
COURIER_BATCH_RADIUS_KM = float(os.getenv("COURIER_BATCH_RADIUS_KM", "1.5"))
# Lokatsiyasi shuncha daqiqa yangilanmagan Online kuryer avtomatik Offline qilinadi (jonli lokatsiya ulashayotganlar bundan mustasno)
COURIER_STALE_MINUTES = int(os.getenv("COURIER_STALE_MINUTES", "30"))
# Jonli lokatsiya tugashiga shuncha daqiqa qolganda kuryerga eslatma
LIVE_LOCATION_REMIND_MINUTES = int(os.getenv("LIVE_LOCATION_REMIND_MINUTES", "10"))

# Shaxsiy ma'lumotlarni saqlash muddati, kun (apps/core/retention.py; Maxfiylik siyosatida ham shu muddatlar)
ORDER_PII_RETENTION_DAYS = int(os.getenv("ORDER_PII_RETENTION_DAYS", "365"))
EVENT_REQUEST_RETENTION_DAYS = int(os.getenv("EVENT_REQUEST_RETENTION_DAYS", "365"))
COURIER_GPS_RETENTION_DAYS = int(os.getenv("COURIER_GPS_RETENTION_DAYS", "7"))
ACCESS_LOG_RETENTION_DAYS = int(os.getenv("ACCESS_LOG_RETENTION_DAYS", "90"))
ABANDONED_CART_RETENTION_DAYS = int(os.getenv("ABANDONED_CART_RETENTION_DAYS", "30"))

# Parolni tiklash havolasi 1 soat amal qiladi
PASSWORD_RESET_TIMEOUT = 60 * 60

# --- django-axes: parolni taxmin qilishdan himoya ---
AXES_FAILURE_LIMIT = 5                      # 5 ta xato urinish
AXES_COOLOFF_TIME = 0.25                    # → 15 daqiqa blok (soatda)
AXES_LOCKOUT_PARAMETERS = [["username", "ip_address"]]
AXES_USERNAME_FORM_FIELD = "identifier"
# Sayt ("identifier") va Django admin ("username") kirish oynalari — ikkalasida ham login hisobga olinadi
AXES_USERNAME_CALLABLE = "apps.core.ratelimit.axes_username"
AXES_RESET_ON_SUCCESS = True
AXES_LOCKOUT_CALLABLE = "apps.accounts.views.lockout_response"
# Blok "login + haqiqiy IP" bo'yicha: begona odam xodimning loginini bilsa ham, faqat O'ZINI bloklaydi.
# Proksi ortida IP soxtalashtirilmasligi uchun — apps.core.ratelimit.trusted_client_ip.
AXES_CLIENT_IP_CALLABLE = "apps.core.ratelimit.trusted_client_ip"
# Bo'sh — REMOTE_ADDR (Caddy + daphne --proxy-headers). Cloudflare orqasida: CLIENT_IP_HEADER=HTTP_CF_CONNECTING_IP
CLIENT_IP_HEADER = os.getenv("CLIENT_IP_HEADER", "").strip()

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "uz"
TIME_ZONE = "Asia/Tashkent"
USE_I18N = True
USE_TZ = True

LANGUAGES = [
    ("uz", "O'zbekcha"),
    ("ru", "Русский"),
    ("en", "English"),
]
LOCALE_PATHS = [BASE_DIR / "locale"]
LANGUAGE_COOKIE_AGE = 60 * 60 * 24 * 365

# --- django-modeltranslation: bazadagi matnlar 3 tilda (name_uz, name_ru, name_en) ---
MODELTRANSLATION_DEFAULT_LANGUAGE = "uz"
MODELTRANSLATION_LANGUAGES = ("uz", "ru", "en")
MODELTRANSLATION_FALLBACK_LANGUAGES = ("uz", "ru", "en")

# Email (parolni tiklash). DEBUG da xatlar konsolga chiqadi.
EMAIL_BACKEND = os.getenv(
    "EMAIL_BACKEND",
    "django.core.mail.backends.console.EmailBackend" if DEBUG else "django.core.mail.backends.smtp.EmailBackend",
)
EMAIL_HOST = os.getenv("EMAIL_HOST", "")
EMAIL_PORT = int(os.getenv("EMAIL_PORT", "587"))
EMAIL_HOST_USER = os.getenv("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.getenv("EMAIL_HOST_PASSWORD", "")
EMAIL_USE_TLS = env_bool("EMAIL_USE_TLS", True)
# 465 port (Yandex, Mail.ru): EMAIL_USE_SSL=True va EMAIL_USE_TLS=False (ikkalasi birga bo'lmaydi)
EMAIL_USE_SSL = env_bool("EMAIL_USE_SSL", False)
if EMAIL_USE_SSL:
    EMAIL_USE_TLS = False
DEFAULT_FROM_EMAIL = os.getenv("DEFAULT_FROM_EMAIL", "PizzaShop <no-reply@pizzashop.uz>")
EMAIL_TIMEOUT = int(os.getenv("EMAIL_TIMEOUT", "10"))  # SMTP javob bermasa so'rov osilib qolmasin
# Email haqiqatan yuborila oladimi: SMTP uchun EMAIL_HOST shart (konsol / test backendlari — har doim "ha")
EMAIL_ENABLED = bool(EMAIL_HOST) or not EMAIL_BACKEND.endswith("smtp.EmailBackend")

STATIC_URL = "static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"
MEDIA_URL = "media/"
MEDIA_ROOT = BASE_DIR / "media"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# --- Telegram ---
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_ADMIN_CHAT_ID = os.getenv("TELEGRAM_ADMIN_CHAT_ID", "")
# Ixtiyoriy: oshxona guruhi (bo'sh bo'lsa yangi buyurtmalar faqat admin guruhiga boradi)
TELEGRAM_KITCHEN_CHAT_ID = os.getenv("TELEGRAM_KITCHEN_CHAT_ID", "")
WEBAPP_URL = os.getenv("WEBAPP_URL", "")
# Alohida KURYER boti (bot/courier_bot.py, python manage.py runcourierbot): kuryerga buyurtmalar, Online/GPS,
# 📦 Oldim → 🛵 Yo'ldaman → 📍 Keldim → ✅ Yetkazib berildi. Mijozlarga xabarlar — asosiy bot (TELEGRAM_BOT_TOKEN) orqali.
TELEGRAM_COURIER_BOT_TOKEN = os.getenv("TELEGRAM_COURIER_BOT_TOKEN", "").strip()
TELEGRAM_COURIER_BOT_USERNAME = os.getenv("TELEGRAM_COURIER_BOT_USERNAME", "").strip().lstrip("@")
# Testlar hech qachon haqiqiy Telegramga xabar yubormasin (kerakli testlar override_settings bilan soxta token beradi)
if len(sys.argv) > 1 and sys.argv[1] == "test":
    TELEGRAM_BOT_TOKEN = TELEGRAM_ADMIN_CHAT_ID = TELEGRAM_KITCHEN_CHAT_ID = ""
    TELEGRAM_COURIER_BOT_TOKEN = TELEGRAM_COURIER_BOT_USERNAME = ""

# --- To'lov tizimlari ---
CLICK = {
    "SERVICE_ID": os.getenv("CLICK_SERVICE_ID", ""),
    "MERCHANT_ID": os.getenv("CLICK_MERCHANT_ID", ""),
    "SECRET_KEY": os.getenv("CLICK_SECRET_KEY", ""),
}
PAYME = {
    "MERCHANT_ID": os.getenv("PAYME_MERCHANT_ID", ""),
    "SECRET_KEY": os.getenv("PAYME_SECRET_KEY", ""),
    "TEST_MODE": env_bool("PAYME_TEST_MODE", True),
}

X_FRAME_OPTIONS = "SAMEORIGIN"

# Content-Security-Policy (apps/core/middleware.py → build_csp). True — faqat kuzatish (bloklamaydi), yangi tashqi
# xizmat ulashda vaqtincha yoqib, brauzer konsolidagi ogohlantirishlarga qarab ruxsat qo'shiladi.
CSP_REPORT_ONLY = env_bool("CSP_REPORT_ONLY", False)
CSP_EXTRA_SCRIPT_SRC = os.getenv("CSP_EXTRA_SCRIPT_SRC", "").strip()
CSP_EXTRA_CONNECT_SRC = os.getenv("CSP_EXTRA_CONNECT_SRC", "").strip()
CSP_EXTRA_IMG_SRC = os.getenv("CSP_EXTRA_IMG_SRC", "").strip()

# ngrok / cloudflared HTTPS ni o'zi tugatadi va Django ga http orqali uzatadi — asl sxema shu sarlavhada keladi
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

SECURE_CONTENT_TYPE_NOSNIFF = True
# OpenStreetMap xarita plitkalari Referer sarlavhasisiz so'rovlarni 403 "Access blocked" bilan rad etadi.
# strict-origin-when-cross-origin (brauzerlar standarti): boshqa saytlarga faqat sayt manzili (https://domen/)
# boradi — sahifa yo'li va parametrlari hech qachon oshkor bo'lmaydi.
SECURE_REFERRER_POLICY = "strict-origin-when-cross-origin"
if not DEBUG:
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_HSTS_SECONDS = int(os.getenv("SECURE_HSTS_SECONDS", "2592000"))  # 30 kun
    SECURE_HSTS_INCLUDE_SUBDOMAINS = env_bool("SECURE_HSTS_INCLUDE_SUBDOMAINS", False)

# Telegram Web / Desktop Mini App'ni boshqa sayt (web.telegram.org) ichida ochadi. U yerda ham sessiya
# ishlashi uchun cookie'lar SameSite=None bo'lishi kerak. Faqat HTTPS da ishlaydi; mobil Telegram uchun shart emas.
if env_bool("CROSS_SITE_COOKIES", False):
    SESSION_COOKIE_SAMESITE = CSRF_COOKIE_SAMESITE = "None"
    SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = True

# Saytning ochiq manzili (Telegram aksiya xabaridagi "Buyurtma berish" tugmasi uchun), masalan https://pizzashop.uz/
SITE_URL = os.getenv("SITE_URL", "")

_TESTING = len(sys.argv) > 1 and sys.argv[1] == "test"

# --- SMS va telefonni tasdiqlash (OTP) ---
# console — kod konsolga (log) chiqadi (ishlab chiqish); eskiz — Eskiz.uz orqali haqiqiy SMS
SMS_BACKEND = os.getenv("SMS_BACKEND", "").strip() or ("console" if DEBUG else "eskiz")
ESKIZ_EMAIL = os.getenv("ESKIZ_EMAIL", "")
ESKIZ_PASSWORD = os.getenv("ESKIZ_PASSWORD", "")
SMS_SENDER = os.getenv("SMS_SENDER", "4546")
# Buyurtma berishdan oldin telefon SMS kod bilan tasdiqlanadimi (soxta buyurtmalardan himoya)
PHONE_VERIFICATION_REQUIRED = env_bool("PHONE_VERIFICATION_REQUIRED", True)
# Mijozlar FAQAT Telegram orqali kiradi / ro'yxatdan o'tadi (raqamni Telegram tasdiqlaydi). SMS, parol, Google
# kirishlari yopiq va saytda ko'rinmaydi. SMS (Eskiz) ulangach qaytarish: CUSTOMER_TELEGRAM_ONLY=False
CUSTOMER_TELEGRAM_ONLY = env_bool("CUSTOMER_TELEGRAM_ONLY", True)
# Eskiz test rejimi (akkaunt hali faollashtirilmagan): Eskiz faqat o'zining test matnini qabul qiladi —
# SMS shu matn bilan yuboriladi, haqiqiy kod esa saytda ko'rsatiladi (yolg'on buyurtma himoyasi sinovi uchun).
ESKIZ_TEST_MODE = env_bool("ESKIZ_TEST_MODE", False)
ESKIZ_TEST_TEXT = os.getenv("ESKIZ_TEST_TEXT", "Bu Eskiz dan test")
# SMS sandbox (test) rejimi: True — SMS umuman yuborilmaydi, 4 xonali kod terminalga chiqadi va
# kirish oynasi tepasida "[TEST] SMS kodingiz: XXXX" ko'rinadi. False — Eskiz.uz orqali haqiqiy SMS.
SMS_TEST_MODE = env_bool("SMS_TEST_MODE", DEBUG)
if SMS_TEST_MODE:
    SMS_BACKEND = "console"
elif not os.getenv("SMS_BACKEND", "").strip():
    SMS_BACKEND = "eskiz"
# Telefon orqali kirish: bitta raqamga soatiga nechta SMS (limit himoyasi)
LOGIN_SMS_PER_HOUR = int(os.getenv("LOGIN_SMS_PER_HOUR", "3"))
# Shuncha kun nofaol bo'lgan raqam bilan yangi odam kirsa — eski profil arxivlanadi, toza profil ochiladi
PHONE_RECYCLE_DAYS = int(os.getenv("PHONE_RECYCLE_DAYS", "180"))
if _TESTING:
    SMS_TEST_MODE = False
    # Mavjud testlar tasdiqlashsiz ishlaydi; OTP testlari override_settings bilan yoqadi
    PHONE_VERIFICATION_REQUIRED = False
    SMS_BACKEND = "console"
    # Mavjud (SMS / parol) testlar uchun; Telegram-only testlari override_settings bilan yoqadi
    CUSTOMER_TELEGRAM_ONLY = False

# --- WebSocket (Django Channels): xodim panellari real-time yangilanadi (apps/dashboard/realtime.py) ---
# REDIS_URL bo'lsa Redis kanal qatlami — web va bot (alohida jarayonlar) bir-biriga xabar bera oladi.
# Bo'lmasa — xotira (faqat bitta jarayon ichida; bot o'zgarishlari panellarga polling orqali yetib boradi).
ASGI_APPLICATION = "config.asgi.application"
if os.getenv("REDIS_URL", "").strip() and not _TESTING:
    CHANNEL_LAYERS = {"default": {"BACKEND": "channels_redis.core.RedisChannelLayer", "CONFIG": {"hosts": [os.getenv("REDIS_URL").strip()], "prefix": "pz-ws"}}}
else:
    CHANNEL_LAYERS = {"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}}

# --- Kesh: REDIS_URL bo'lsa Redis (bir nechta worker uchun shart: OTP, rate-limit), aks holda xotira ---
REDIS_URL = os.getenv("REDIS_URL", "").strip()
if REDIS_URL and not _TESTING:
    CACHES = {"default": {"BACKEND": "django.core.cache.backends.redis.RedisCache", "LOCATION": REDIS_URL, "KEY_PREFIX": "pz"}}
else:
    CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "pizzashop"}}

# So'rovlar sonini cheklash (buyurtma, SMS, sharh API lari). Testlarda o'chiq (alohida test yoqadi).
RATELIMIT_ENABLED = env_bool("RATELIMIT_ENABLED", True) and not _TESTING

# --- Web Push (PWA bildirishnomalari). Kalitlar: python manage.py generate_vapid_keys ---
VAPID_PUBLIC_KEY = os.getenv("VAPID_PUBLIC_KEY", "").strip()
VAPID_PRIVATE_KEY = os.getenv("VAPID_PRIVATE_KEY", "").strip()
VAPID_SUBJECT = os.getenv("VAPID_SUBJECT", "mailto:admin@pizzashop.uz")

# collectstatic qilinmagan (lokal) muhitda WhiteNoise "staticfiles papkasi yo'q" deb ogohlantiradi — keraksiz shovqin
import warnings  # noqa: E402

warnings.filterwarnings("ignore", message="No directory at")

# --- Statik fayllar: WhiteNoise (gunicorn o'zi beradi, siqilgan holda) ---
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedStaticFilesStorage"},
}
# Brauzer statik fayllarni (CSS, JS, shrift, rasm) 7 kun keshlaydi — har sahifada qayta so'ramaydi.
# CSS/JS manzilida ?v=<versiya> bor (asset_version): yangi deployda darhol yangilanadi.
WHITENOISE_MAX_AGE = 0 if DEBUG else int(os.getenv("STATIC_MAX_AGE", str(7 * 24 * 3600)))

# --- Loglar: konsolga (Docker loglari), xatolar alohida ---
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")
# Xatolar haqida Telegram ogohlantirishlari: dasturchi / egasi bor shaxsiy chat yoki alohida guruh ID si.
# Bo'sh — o'chiq. Admin (operatorlar) guruhiga qo'ymang: texnik xabarlar buyurtmalar orasida yo'qolib ketadi.
TELEGRAM_ALERT_CHAT_ID = "" if _TESTING else os.getenv("TELEGRAM_ALERT_CHAT_ID", "").strip()
_LOG_HANDLERS = ["console"] if _TESTING else ["console", "telegram_alert"]
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"plain": {"format": "%(asctime)s %(levelname)s %(name)s: %(message)s"}},
    "handlers": {
        "console": {"class": "logging.StreamHandler", "formatter": "plain"},
        # ERROR va undan yuqori → Telegram (TELEGRAM_ALERT_CHAT_ID bo'sh bo'lsa hech narsa qilmaydi). apps/core/monitoring.py
        "telegram_alert": {"class": "apps.core.monitoring.TelegramAlertHandler", "level": "ERROR"},
    },
    "root": {"handlers": _LOG_HANDLERS, "level": "WARNING" if _TESTING else LOG_LEVEL},
    "loggers": {
        "django": {"handlers": _LOG_HANDLERS, "level": "CRITICAL" if _TESTING else "WARNING", "propagate": False},
        "axes": {"handlers": ["console"], "level": "WARNING", "propagate": False},
        "apps": {"handlers": _LOG_HANDLERS, "level": "WARNING" if _TESTING else LOG_LEVEL, "propagate": False},
    },
}

# --- Sentry: xatolarni kuzatish (SENTRY_DSN bo'lsa) ---
SENTRY_DSN = os.getenv("SENTRY_DSN", "").strip()
if SENTRY_DSN and not _TESTING:
    import sentry_sdk

    sentry_sdk.init(
        dsn=SENTRY_DSN,
        environment=os.getenv("SENTRY_ENVIRONMENT", "production" if not DEBUG else "development"),
        traces_sample_rate=float(os.getenv("SENTRY_TRACES_RATE", "0.05")),
        send_default_pii=False,  # mijozlarning telefon / IP manzili Sentry ga yuborilmaydi
    )
# "Google bilan kirish" (Google Identity Services): Google Cloud Console → OAuth Client ID (Web application).
# Bo'sh bo'lsa Google tugmasi "tez orada" deb ko'rsatiladi.
GOOGLE_CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID", "").strip()

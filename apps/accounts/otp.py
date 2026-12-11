"""
Telefonni SMS kod (OTP) bilan tasdiqlash — soxta buyurtmalardan himoya.

  send_code(phone, ip)   → 4 xonali kod SMS bilan yuboriladi (keshda faqat uning xeshi saqlanadi, 5 daqiqa);
  check_code(phone, code) → to'g'ri bo'lsa True; 5 ta xato urinishdan keyin kod bekor bo'ladi;
  mark_verified(request, phone) → sessiyada 30 kun "tasdiqlangan" (va kirgan mijozning profilida);
  is_verified(request, phone) → buyurtma berishda tekshiriladi (apps.orders.views.place_order_view).

Cheklovlar: bitta raqamga qayta yuborish — 60 soniyadan keyin, soatiga 3 ta (LOGIN_SMS_PER_HOUR); bitta IP dan soatiga 10 ta.
SMS_TEST_MODE=True (sandbox): SMS yuborilmaydi — kod terminalga chiqadi va javobda debugCode sifatida qaytadi.
Kirgan mijoz: Telegram orqali ulashilgan (imzolangan) yoki ilgari SMS bilan tasdiqlangan raqami qayta so'ralmaydi.
"""
import hashlib
import hmac
import secrets
import time

from django.conf import settings
from django.core.cache import cache
from django.utils import timezone
from django.utils.translation import gettext as _

from apps.core.ratelimit import hit


CODE_LENGTH = 4
CODE_TTL = 5 * 60
RESEND_SECONDS = 60
MAX_ATTEMPTS = 5
IP_SENDS_PER_HOUR = 10
VERIFIED_DAYS = 30
SESSION_KEY = "verified_phones"


def _hash(phone: str, code: str) -> str:
    return hmac.new(settings.SECRET_KEY.encode(), f"{phone}:{code}".encode(), hashlib.sha256).hexdigest()


def send_code(phone: str, ip: str) -> dict:
    """{"ok": True, "resendIn": 60, ["debugCode"]} yoki {"ok": False, "error": ..., ["resendIn"]}."""
    from apps.notifications.sms import send_sms

    until = cache.get(f"otp:cool:{phone}")
    if until:
        wait = max(int(until - time.time()), 1)
        return {"ok": False, "error": _("Please wait before requesting a new code."), "resendIn": wait}
    if not _phone_quota(phone):
        return {"ok": False, "error": limit_message(), "limit": True}
    if not hit(f"otp:ip:{ip}", IP_SENDS_PER_HOUR, 3600):
        return {"ok": False, "error": limit_message(), "limit": True}

    code = "".join(secrets.choice("0123456789") for _i in range(CODE_LENGTH))
    text = _("%(name)s: your confirmation code is %(code)s") % {"name": _site_name(), "code": code}
    if settings.SMS_TEST_MODE:
        # Sandbox: haqiqiy SMS yuborilmaydi — kod terminalda (runserver oynasida) ko'rinadi
        print(f"[TEST] SMS kod -> {phone}: {code}", flush=True)
    elif not send_sms(phone, text):
        return {"ok": False, "error": _("Could not send the SMS. Please try again later.")}
    cache.set(f"otp:code:{phone}", {"hash": _hash(phone, code), "attempts": 0}, timeout=CODE_TTL)
    cache.set(f"otp:cool:{phone}", time.time() + RESEND_SECONDS, timeout=RESEND_SECONDS)
    result = {"ok": True, "resendIn": RESEND_SECONDS}
    if settings.SMS_TEST_MODE or (settings.DEBUG and settings.SMS_BACKEND == "console") or (settings.SMS_BACKEND == "eskiz" and settings.ESKIZ_TEST_MODE):
        # Lokal ishlab chiqish yoki Eskiz test rejimi (SMS'da kod bo'lmaydi): kod SMS oynasida ko'rsatiladi
        result["debugCode"] = code
    return result


def sends_per_hour() -> int:
    return max(int(getattr(settings, "LOGIN_SMS_PER_HOUR", 3)), 1)


def limit_message() -> str:
    return _("Request limit reached (%(n)s/%(n)s per hour). Please try again later.") % {"n": sends_per_hour()}


def _phone_quota(phone: str) -> bool:
    """Bitta raqamga soatiga N ta SMS (RATELIMIT_ENABLED ga bog'liq emas — SMS pullik). True — ruxsat."""
    key, now = f"otp:quota:{phone}", time.time()
    sent = [t for t in (cache.get(key) or []) if now - t < 3600]
    if len(sent) >= sends_per_hour():
        return False
    sent.append(now)
    cache.set(key, sent, timeout=3600)
    return True


def check_code(phone: str, code: str) -> str | None:
    """None — kod to'g'ri (va o'chiriladi), aks holda xato matni."""
    key = f"otp:code:{phone}"
    entry = cache.get(key)
    if not entry:
        return _("The code has expired. Request a new one.")
    code = "".join(ch for ch in str(code or "") if ch.isdigit())
    if hmac.compare_digest(entry["hash"], _hash(phone, code)):
        cache.delete(key)
        return None
    entry["attempts"] += 1
    if entry["attempts"] >= MAX_ATTEMPTS:
        cache.delete(key)
        return _("Too many wrong attempts. Request a new code.")
    cache.set(key, entry, timeout=CODE_TTL)
    return _("Wrong code. Attempts left: %(n)s") % {"n": MAX_ATTEMPTS - entry["attempts"]}


def mark_verified(request, phone: str) -> None:
    phones = dict(request.session.get(SESSION_KEY) or {})
    phones[phone] = int(time.time())
    request.session[SESSION_KEY] = dict(sorted(phones.items(), key=lambda kv: kv[1])[-5:])

    user = request.user
    if user.is_authenticated and user.is_customer:
        from .models import User

        fields = ["phone_verified_at"]
        if not user.phone and not User.objects.filter(phone=phone, role=User.Role.CUSTOMER).exclude(pk=user.pk).exists():
            user.phone = phone
            fields.append("phone")
        if user.phone == phone:
            user.phone_verified_at = timezone.now()
            user.save(update_fields=fields)


def is_verified(request, phone: str) -> bool:
    if not phone:
        return False
    user = request.user
    if user.is_authenticated and user.phone == phone and user.phone_verified_at:
        return True
    at = (request.session.get(SESSION_KEY) or {}).get(phone)
    return bool(at and time.time() - at < VERIFIED_DAYS * 86400)


def _site_name() -> str:
    from apps.core.models import SiteSettings

    return SiteSettings.load().name

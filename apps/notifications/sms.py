"""
SMS yuborish. Backend `settings.SMS_BACKEND`:

  console — matn logga yoziladi va `outbox` ro'yxatiga qo'shiladi (ishlab chiqish va testlar);
  eskiz   — Eskiz.uz (https://notify.eskiz.uz): ESKIZ_EMAIL / ESKIZ_PASSWORD bilan token olinadi
            (keshda ~29 kun saqlanadi), 401 bo'lsa bir marta yangilanadi.

Eslatma: Eskiz'da yuboriladigan matn shabloni kabinetda oldindan tasdiqlangan bo'lishi kerak
(masalan: "PizzaShop: tasdiqlash kodi 1234").

ESKIZ_TEST_MODE=True — Eskiz akkaunti hali faollashtirilmagan (test): Eskiz faqat o'z test matnini
("Bu Eskiz dan test") qabul qiladi. SMS shu matn bilan haqiqatan yuboriladi (integratsiya va raqam tekshiriladi),
haqiqiy kod esa saytdagi SMS oynasida ko'rsatiladi (apps/accounts/otp.py → debugCode).
"""
import logging

import requests
from django.conf import settings
from django.core.cache import cache

logger = logging.getLogger(__name__)

ESKIZ_API = "https://notify.eskiz.uz/api"
TOKEN_CACHE_KEY = "sms:eskiz:token"
outbox: list[dict] = []  # console backend: yuborilgan xabarlar (testlar tekshiradi)


def _eskiz_token(force: bool = False) -> str | None:
    token = None if force else cache.get(TOKEN_CACHE_KEY)
    if token:
        return token
    try:
        res = requests.post(f"{ESKIZ_API}/auth/login", data={"email": settings.ESKIZ_EMAIL, "password": settings.ESKIZ_PASSWORD}, timeout=10)
        res.raise_for_status()
        token = res.json()["data"]["token"]
    except (requests.RequestException, KeyError, ValueError) as e:
        logger.error("Eskiz: token olinmadi: %s", e)
        return None
    cache.set(TOKEN_CACHE_KEY, token, timeout=29 * 24 * 3600)
    return token


def _send_eskiz(phone: str, text: str) -> bool:
    if not (settings.ESKIZ_EMAIL and settings.ESKIZ_PASSWORD):
        logger.error("Eskiz: ESKIZ_EMAIL / ESKIZ_PASSWORD sozlanmagan — SMS yuborilmadi")
        return False
    if settings.ESKIZ_TEST_MODE:
        logger.warning("Eskiz TEST rejimi → %s: asl matn: %s", phone, text)
        text = settings.ESKIZ_TEST_TEXT
    payload = {"mobile_phone": phone.lstrip("+"), "message": text, "from": settings.SMS_SENDER}
    for attempt in range(2):
        token = _eskiz_token(force=attempt > 0)
        if not token:
            return False
        try:
            res = requests.post(f"{ESKIZ_API}/message/sms/send", data=payload, headers={"Authorization": f"Bearer {token}"}, timeout=10)
        except requests.RequestException as e:
            logger.error("Eskiz: tarmoq xatosi: %s", e)
            return False
        if res.status_code == 401 and attempt == 0:
            continue  # token eskirgan — yangisini olib qayta urinamiz
        if res.ok:
            return True
        logger.error("Eskiz: SMS yuborilmadi (%s): %s", res.status_code, res.text[:300])
        return False
    return False


def send_sms(phone: str, text: str) -> bool:
    """phone: +998XXXXXXXXX. True — provayder qabul qildi."""
    if settings.SMS_BACKEND == "eskiz":
        return _send_eskiz(phone, text)
    outbox.append({"phone": phone, "text": text})
    del outbox[:-50]
    logger.warning("SMS (console) → %s: %s", phone, text)
    return True

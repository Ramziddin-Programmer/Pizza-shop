"""
Telegram orqali kirish: imzoni tekshirish va foydalanuvchini bazadagi profilga bog'lash.

Ikki manba bor, ikkalasi ham bot tokeni bilan imzolanadi:
- Telegram Web App (Mini App) — `Telegram.WebApp.initData` satri:
  https://core.telegram.org/bots/webapps#validating-data-received-via-the-mini-app
- Login Widget (saytdagi "Log in with Telegram") — `Telegram.Login.auth()` qaytargan obyekt:
  https://core.telegram.org/widgets/login#checking-authorization

Bu modul bot (bot/) va sayt (views.py) uchun umumiy.
"""
import hashlib
import hmac
import json
import time
from urllib.parse import parse_qsl

from django.conf import settings

from .backends import normalize_phone
from .models import User, generate_username

# Imzo shuncha vaqtdan eski bo'lsa qabul qilinmaydi (qayta ishlatishdan himoya)
MAX_AUTH_AGE = 24 * 60 * 60


class TelegramAuthError(Exception):
    pass


def bot_id() -> str:
    """Tokenning ':' dan oldingi qismi — botning ochiq ID si (Login Widget uchun kerak, maxfiy emas)."""
    return (settings.TELEGRAM_BOT_TOKEN or "").split(":", 1)[0]


def _check_age(auth_date) -> None:
    try:
        age = time.time() - int(auth_date)
    except (TypeError, ValueError):
        raise TelegramAuthError("auth_date yo'q") from None
    if age > MAX_AUTH_AGE:
        raise TelegramAuthError("Imzo muddati o'tgan")


def verify_webapp_contact(response: str) -> dict:
    """Telegram.WebApp.requestContact() javobi (imzolangan) → {"user_id", "phone_number", ...}."""
    pairs = _verify_webapp_signed(response)
    try:
        contact = json.loads(pairs.get("contact", ""))
    except ValueError:
        raise TelegramAuthError("contact yo'q") from None
    if not isinstance(contact, dict) or not contact.get("user_id") or not contact.get("phone_number"):
        raise TelegramAuthError("contact yo'q")
    return contact


def verify_webapp_init_data(init_data: str) -> dict:
    """initData ni tekshiradi va Telegram foydalanuvchisini (dict: id, first_name, ...) qaytaradi."""
    pairs = _verify_webapp_signed(init_data)
    try:
        user = json.loads(pairs.get("user", ""))
    except ValueError:
        raise TelegramAuthError("user yo'q") from None
    if not isinstance(user, dict) or not user.get("id"):
        raise TelegramAuthError("user yo'q")
    return user


def _verify_webapp_signed(query: str) -> dict:
    """Mini App bergan imzolangan satr (initData yoki requestContact javobi) → maydonlar. Imzo noto'g'ri — xato."""
    token = settings.TELEGRAM_BOT_TOKEN
    if not token:
        raise TelegramAuthError("TELEGRAM_BOT_TOKEN sozlanmagan")
    pairs = dict(parse_qsl(query or "", keep_blank_values=True, strict_parsing=False))
    received = pairs.pop("hash", "")
    pairs.pop("signature", None)  # Ed25519 imzo (uchinchi tomonlar uchun) — hash tekshiruvida ishtirok etmaydi
    if not received:
        raise TelegramAuthError("hash yo'q")
    check_string = "\n".join(f"{k}={v}" for k, v in sorted(pairs.items()))
    secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    expected = hmac.new(secret, check_string.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, received):
        raise TelegramAuthError("Imzo noto'g'ri")
    _check_age(pairs.get("auth_date"))
    return pairs


def verify_login_widget(data: dict) -> dict:
    """Login Widget ma'lumotini tekshiradi va uni (id, first_name, username, ...) qaytaradi."""
    token = settings.TELEGRAM_BOT_TOKEN
    if not token:
        raise TelegramAuthError("TELEGRAM_BOT_TOKEN sozlanmagan")
    fields = {k: str(v) for k, v in (data or {}).items() if v is not None}
    received = fields.pop("hash", "")
    if not received or not fields.get("id"):
        raise TelegramAuthError("hash yo'q")
    check_string = "\n".join(f"{k}={v}" for k, v in sorted(fields.items()))
    secret = hashlib.sha256(token.encode()).digest()
    expected = hmac.new(secret, check_string.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, received):
        raise TelegramAuthError("Imzo noto'g'ri")
    _check_age(fields.get("auth_date"))
    return {**fields, "id": int(fields["id"])}


def _is_stub(user: User) -> bool:
    """Faqat Telegram orqali avtomatik yaratilgan, hech narsasi yo'q profil (birlashtirishda o'chirsa bo'ladi)."""
    return (
        user.is_customer
        and not user.has_usable_password()
        and not user.email
        and not user.phone
        and not user.orders.exists()
        and user.bonus_balance == 0
    )


def _update_profile(user: User, tg: dict) -> None:
    changed = []
    username = (tg.get("username") or "")[:64]
    if username and user.telegram_username != username:
        user.telegram_username = username
        changed.append("telegram_username")
    if not user.first_name and tg.get("first_name"):
        user.first_name = str(tg["first_name"])[:150]
        user.last_name = str(tg.get("last_name") or "")[:150]
        changed += ["first_name", "last_name"]
    lang = (tg.get("language_code") or "")[:2]
    if user._state.adding and lang in ("uz", "ru", "en"):
        user.language = lang
    if changed and not user._state.adding:
        user.save(update_fields=changed)



SITE_ACCOUNT_PHONE_MESSAGE = (
    "Bu telefon raqami saytdagi profilga tegishli. Saytga parolingiz bilan kiring va "
    "\"Telegram orqali kirish\" tugmasini bosing — profillar ulanadi."
)


def link_telegram_user(tg: dict, phone: str | None = None, current: User | None = None) -> User:
    """Foydalanuvchi va uning buyurtmalari — bitta tranzaksiyada."""
    from apps.core.db import atomic_all

    with atomic_all():
        return _link_telegram_user(tg, phone, current)


def _link_telegram_user(tg: dict, phone: str | None = None, current: User | None = None) -> User:
    """
    Telegram foydalanuvchisini bazadagi profilga bog'laydi (parolsiz):
    0) `current` — saytga parol bilan kirib turgan mijoz: Telegram shu profilga ulanadi (egalik parol bilan isbotlangan);
    1) telegram_id bo'yicha topiladi;
    2) telefon berilgan bo'lsa (botda kontakt ulashilganda) — shu telefonli sayt profiliga ulanadi; Telegram
       profilida buyurtma/savatcha bo'lsa, ular sayt profiliga ko'chiriladi (merge_into);
    3) hech biri bo'lmasa — yangi mijoz profili yaratiladi.
    """
    tg_id = int(tg["id"])
    phone = normalize_phone(phone) if phone else None
    user = User.objects.select_for_update().filter(telegram_id=tg_id).first()

    if current is not None and getattr(current, "is_authenticated", False) and current.is_customer:
        current = User.objects.select_for_update().get(pk=current.pk)
        if current.telegram_id is None:
            if user is not None:
                if not _is_stub(user):
                    raise TelegramAuthError("Bu Telegram akkaunti boshqa profilga ulangan. Operatorga murojaat qiling.")
                user.delete()  # bo'sh Telegram profili o'rniga sayt profili
            current.telegram_id = tg_id
            current.save(update_fields=["telegram_id"])
            user = current

    if phone:
        from .phone_auth import is_stale, recycle_phone

        # Faqat mijoz profili (kuryerning ish hisobi alohida kuryer botida /login bilan ulanadi: User.courier_tg_id)
        owner = User.objects.select_for_update().filter(phone=phone, role=User.Role.CUSTOMER).first()
        if owner and owner.pk != getattr(user, "pk", None) and is_stale(owner) and owner.telegram_id != tg_id:
            # Raqam 180+ kun nofaol: operator uni yangi odamga bergan — eski profil arxivlanadi, yangisi toza
            recycle_phone(owner)
            owner = None
        # Sayt profili shu raqam bilan va raqami tasdiqlangan (SMS kod yoki "Telegram orqali kirish") bo'lsa — Telegram
        # kontakti (Telegram raqamni tasdiqlagan) unga ulanadi: sayt va bot buyurtmalari, savatchasi bitta profilda.
        # Raqami tasdiqlanmagan parolli profilga ulanmaydi: begona odam boshqaning raqami bilan ro'yxatdan o'tgan
        # bo'lishi mumkin. Bunday mijoz saytga paroli bilan kirib "Telegram orqali kirish" ni bossa — profillar birlashadi.
        # Telegram-only rejimida parol bilan kirib bo'lmaydi: eski mijoz o'z profiliga faqat shu yo'l bilan qaytadi.
        # Raqam egaligini Telegram isbotladi — profil (buyurtmalar, keshbek) raqam egasiga beriladi.
        if (owner and owner.pk != getattr(user, "pk", None) and owner.has_usable_password() and not owner.phone_verified_at
                and not settings.CUSTOMER_TELEGRAM_ONLY):
            raise TelegramAuthError(SITE_ACCOUNT_PHONE_MESSAGE)
        if owner and user and owner.pk != user.pk:
            if owner.telegram_id and owner.telegram_id != tg_id:
                raise TelegramAuthError("Bu telefon raqami boshqa Telegram akkauntiga bog'langan.")
            if _is_stub(user):
                user.delete()  # bo'sh Telegram profili o'rniga sayt profili ishlatiladi
                user = None
            else:
                # Telegram profilida buyurtmalar/savatcha bor — hammasi sayt profiliga ko'chiriladi, hech narsa yo'qolmaydi
                from .merge import merge_into

                user = merge_into(user, owner)
        if owner and user is None:
            if owner.telegram_id and owner.telegram_id != tg_id:
                raise TelegramAuthError("Bu telefon raqami boshqa Telegram akkauntiga bog'langan.")
            owner.telegram_id = tg_id
            owner.save(update_fields=["telegram_id"])
            user = owner
        elif user is not None and not user.phone:
            user.phone = phone
            user.save(update_fields=["phone"])

    if user is None:
        base = tg.get("username") or f"tg{tg_id}"
        user = User(
            username=generate_username(base=base),
            telegram_id=tg_id,
            phone=phone,
            role=User.Role.CUSTOMER,
        )
        user.set_unusable_password()
        _update_profile(user, tg)
        user.save()
    else:
        _update_profile(user, tg)
    # Telegram kontakti imzolangan: raqam Telegram tomonidan tasdiqlangan — buyurtmada SMS kod so'ralmaydi
    if phone and user.phone == phone and not user.phone_verified_at:
        from django.utils import timezone

        user.phone_verified_at = timezone.now()
        user.save(update_fields=["phone_verified_at"])
    return user

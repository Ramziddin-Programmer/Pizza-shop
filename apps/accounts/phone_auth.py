"""
Mijozning telefon raqami + SMS kod orqali kirishi / ro'yxatdan o'tishi (parolsiz).

  1) phone_status(phone) → "login" (raqam bazada bor) | "register" (yangi raqam yoki 180 kun nofaol — qayta ajratilgan);
  2) SMS kod (apps.accounts.otp) tasdiqlangach: login → shu profilga kirish; register → yangi toza profil.

Raqamni qayta ajratish (recycle): operatorlar uzoq ishlatilmagan raqamni boshqa odamga beradi. Raqam
PHONE_RECYCLE_DAYS (180) kun nofaol bo'lsa va shu raqam bilan yangi odam kirsa — eski profil raqamdan ajratiladi
(previous_phone da qoladi), uning saqlangan manzillari arxivlanadi va yangi odamga toza profil ochiladi.
Eski egasining buyurtmalari va keshbeki o'z profilida qoladi (unga operator orqali qaytish mumkin).
"""
from datetime import timedelta

from django.conf import settings
from django.utils import timezone

from .models import Address, User, generate_username


def customers():
    """Telefon + SMS faqat mijoz profillari bilan ishlaydi: xodim hisoblari (ish paneli) bu oqimda ko'rinmaydi."""
    return User.objects.filter(role=User.Role.CUSTOMER)


def find_owner(phone: str) -> User | None:
    """Shu raqamli MIJOZ profili. Xodimning ish hisobi hisobga olinmaydi — u login + parol bilan kiradi."""
    return customers().filter(phone=phone).first()


def last_activity(user: User):
    """Oxirgi faollik: oxirgi kirish, bo'lmasa — oxirgi buyurtma yoki ro'yxatdan o'tgan sana."""
    moments = [user.last_login, user.date_joined]
    try:
        last_order = user.orders.order_by("-created_at").values_list("created_at", flat=True).first()
    except Exception:  # noqa: BLE001 — buyurtmalar bazasi mavjud bo'lmasa ham kirish ishlasin
        last_order = None
    moments.append(last_order)
    return max(m for m in moments if m)


def is_stale(user: User) -> bool:
    """Mijoz profili PHONE_RECYCLE_DAYS kundan beri nofaol (xodim raqamlari hech qachon qayta ajratilmaydi)."""
    if not user.is_customer:
        return False
    days = getattr(settings, "PHONE_RECYCLE_DAYS", 180)
    return last_activity(user) < timezone.now() - timedelta(days=days)


def phone_status(phone: str) -> dict:
    """{"mode": "login"|"register", "recycled": bool}"""
    owner = find_owner(phone)
    if owner is None:
        return {"mode": "register", "recycled": False}
    if is_stale(owner):
        return {"mode": "register", "recycled": True}
    return {"mode": "login", "recycled": False}


def recycle_phone(owner: User) -> None:
    """Eski egasidan raqamni ajratadi va uning manzillarini arxivlaydi (chaqiruvchi atomic_all ichida)."""
    now = timezone.now()
    Address.objects.filter(user_id=owner.pk, is_archived=False).update(is_archived=True, archived_at=now, is_default=False)
    owner.previous_phone = owner.phone or ""
    owner.phone = None
    owner.phone_verified_at = None
    owner.save(update_fields=["previous_phone", "phone", "phone_verified_at"])


def register_customer(phone: str, *, name: str, gender: str, birth_date) -> User:
    """Yangi mijoz (parolsiz, telefoni SMS bilan tasdiqlangan). Raqam eski nofaol profilda bo'lsa — u arxivlanadi."""
    from django.utils.translation import get_language

    from apps.core.db import atomic_all

    with atomic_all():
        owner = customers().select_for_update().filter(phone=phone).first()
        if owner is not None:
            if not is_stale(owner):
                raise ValueError("phone taken")
            recycle_phone(owner)
        user = User(
            phone=phone, first_name=name, gender=gender, birth_date=birth_date,
            role=User.Role.CUSTOMER, language=(get_language() or "uz")[:2], phone_verified_at=timezone.now(),
        )
        user.username = generate_username(phone=phone)
        user.set_unusable_password()
        user.save()
    return user


def change_phone(user: User, phone: str) -> None:
    """Kabinetda raqamni almashtirish (yangi raqam SMS bilan tasdiqlangandan keyin)."""
    from apps.core.db import atomic_all

    with atomic_all():
        owner = customers().select_for_update().filter(phone=phone).exclude(pk=user.pk).first()
        if owner is not None:
            if not is_stale(owner):
                raise ValueError("phone taken")
            recycle_phone(owner)
        user.previous_phone = user.phone or user.previous_phone
        user.phone = phone
        user.phone_verified_at = timezone.now()
        user.save(update_fields=["previous_phone", "phone", "phone_verified_at"])

"""Bot uchun Django ORM so'rovlari (sync → async: sync_to_async)."""
from asgiref.sync import sync_to_async
from django.db.models import Q

from apps.accounts import telegram_link  # noqa: F401 (handlerlar uchun: PREFIX)
from apps.accounts.models import BonusTransaction, User
from apps.accounts.telegram_auth import TelegramAuthError, link_telegram_user  # noqa: F401 (TelegramAuthError — handlerlar uchun)
from apps.core.models import SiteSettings
from apps.orders.models import Order

__all__ = ["TelegramAuthError"]


def tg_dict(tg_user) -> dict:
    """aiogram User → telegram_auth kutadigan dict."""
    return {
        "id": tg_user.id,
        "first_name": tg_user.first_name or "",
        "last_name": tg_user.last_name or "",
        "username": tg_user.username or "",
        "language_code": tg_user.language_code or "",
    }


@sync_to_async
def get_user(telegram_id: int) -> User | None:
    return User.objects.filter(telegram_id=telegram_id).first()


@sync_to_async
def register(tg_user, phone: str | None = None) -> User:
    """/start yoki kontakt ulashilganda: profilni topadi / yaratadi / telefon bo'yicha sayt profiliga bog'laydi."""
    return link_telegram_user(tg_dict(tg_user), phone=phone)


@sync_to_async
def link_pending(token: str) -> bool:
    return telegram_link.is_pending(token)


@sync_to_async
def complete_site_login(token: str, user: User) -> bool:
    user.refresh_from_db()
    return telegram_link.complete(token, user)


@sync_to_async
def remember_site_login(tg_id: int, token: str) -> None:
    telegram_link.remember_for_telegram(tg_id, token)


@sync_to_async
def pop_site_login(tg_id: int) -> str | None:
    return telegram_link.pop_for_telegram(tg_id)


@sync_to_async
def recent_orders(telegram_id: int, limit: int = 5) -> list[Order]:
    user = User.objects.filter(telegram_id=telegram_id).first()
    q = Q(telegram_chat_id=telegram_id)
    if user:
        q |= Q(user=user)
    return list(Order.objects.filter(q).prefetch_related("items").order_by("-created_at")[:limit])


@sync_to_async
def bonus_info(telegram_id: int) -> tuple[User | None, list[BonusTransaction], SiteSettings]:
    user = User.objects.filter(telegram_id=telegram_id).first()
    txs = list(BonusTransaction.objects.filter(user=user).select_related("order")[:5]) if user else []
    return user, txs, SiteSettings.load()


@sync_to_async
def site_settings() -> SiteSettings:
    return SiteSettings.load()


@sync_to_async
def change_order_status(order_id: int, new_status: str, tg_user) -> tuple[bool, str]:
    """Guruhdagi tugma bosilganda. (muvaffaqiyat, javob matni). Mijozga xabar — Order.set_status → notify_status_change."""
    order = Order.objects.filter(pk=order_id).first()
    if order is None:
        return False, "Buyurtma topilmadi"
    if new_status not in Order.Status.values:
        return False, "Noma'lum holat"
    if not order.is_active:
        return False, f"Buyurtma allaqachon yakunlangan: {order.get_status_display()}"
    if order.status == new_status:
        return False, f"Holat allaqachon: {order.get_status_display()}"
    if not order.can_move_to(new_status):
        return False, f"Holatni orqaga qaytarib bo'lmaydi (hozir: {order.get_status_display()})"
    from apps.notifications.telegram import courier_closes

    if new_status == Order.Status.DELIVERED and courier_closes(order):
        return False, "Yetkazib berish buyurtmasini faqat kuryer yopadi (kuryer panelidagi \"✅ Yetkazib berildi\")"
    # Tugmani bosgan xodim botga ulangan bo'lsa — tarix va Audit Log'da uning nomi bilan yoziladi
    staff = User.objects.filter(telegram_id=tg_user.id).exclude(role=User.Role.CUSTOMER).first()
    who = f"@{tg_user.username}" if tg_user.username else f"{tg_user.full_name} (id {tg_user.id})"
    if not order.set_status(new_status, changed_by=staff, note=f"Telegram guruhi: {who}"[:255]):
        return False, f"Buyurtma allaqachon yakunlangan: {order.get_status_display()}"
    return True, f"Holat: {order.get_status_display()}"


@sync_to_async
def recommendation(telegram_id: int) -> dict | None:
    """AI tavsiya (apps/catalog/recommend.py) — o'zbek tilida."""
    from django.utils import translation

    from apps.catalog.recommend import recommend

    user = User.objects.filter(telegram_id=telegram_id).first()
    with translation.override("uz"):
        rec = recommend(user)
        return rec.to_public() if rec else None

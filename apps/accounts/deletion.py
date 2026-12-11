"""
Mijoz o'z profilini o'chiradi (kabinet → "Profilimni o'chirish").

Nima bo'ladi:
  - Profil butunlay o'chiriladi: ism, telefon, email, Telegram / Google bog'lanishi, tug'ilgan sana, keshbek balansi,
    saqlangan manzillar, sevimlilar, sharhlar, savatcha, push obunalari (apps.accounts.signals.cleanup_user_rows).
  - Buyurtmalar hisob-kitob (moliya hisobotlari, soliq) uchun QOLADI, lekin anonim: ism "O'chirilgan mijoz",
    telefon, manzil, koordinatalar, izoh va Telegram chat ID tozalanadi.
  - Tadbir arizalari va baho izohlari ham anonimlashtiriladi.
  - Faol (yetkazilmagan) buyurtma bo'lsa — o'chirib bo'lmaydi (kuryer mijozga qo'ng'iroq qilishi kerak).
  - Audit Log'ga yoziladi (shaxsiy ma'lumotsiz, faqat ID).

Xodimlar profili bu yerda o'chirilmaydi — ularni Super Admin panelda boshqaradi.
"""
from django.db import transaction

DELETED_NAME = "O'chirilgan mijoz"


class AccountDeletionError(Exception):
    pass


def active_orders_count(user) -> int:
    from apps.orders.models import Order

    return Order.objects.filter(user_id=user.pk).exclude(
        status__in=(Order.Status.DELIVERED, Order.Status.CANCELLED)
    ).count()


def anonymize_orders(qs) -> int:
    """Buyurtmalardagi shaxsiy ma'lumotlarni tozalaydi (summalar, taomlar, vaqtlar qoladi)."""
    return qs.update(
        customer_name=DELETED_NAME, phone="", telegram_chat_id=None,
        address_text="", address_details="", latitude=None, longitude=None, comment="",
    )


def delete_customer_account(user, *, request=None) -> None:
    from apps.audit.models import AuditLog
    from apps.audit.services import ANONYMOUS, log_action
    from apps.core.models import EventRequest
    from apps.orders.models import Order, OrderRating

    if not user.is_customer:
        raise AccountDeletionError("Xodim profili bu yerda o'chirilmaydi.")
    if active_orders_count(user):
        raise AccountDeletionError("Faol buyurtma bor.")
    pk = user.pk
    with transaction.atomic():
        orders = Order.objects.filter(user_id=pk)
        n = anonymize_orders(orders)
        OrderRating.objects.filter(user_id=pk).update(comment="", user=None)
        EventRequest.objects.filter(user_id=pk).update(name=DELETED_NAME, phone="", comment="", user=None)
        log_action(
            AuditLog.Action.DELETE, None, actor=ANONYMOUS, request=request, object_repr=f"Mijoz #{pk}",
            note=f"Mijoz profilini o'zi o'chirdi ({n} ta buyurtma anonimlashtirildi)",
        )
        user.delete()  # qolgan bog'liq qatorlar — apps.accounts.signals.cleanup_user_rows

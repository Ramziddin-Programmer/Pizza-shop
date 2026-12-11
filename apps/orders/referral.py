"""
"Do'stingni taklif qil" (referal).

  1) Har bir mijozda shaxsiy kod bor (User.referral_code). Havola: https://sayt/?ref=KOD
     (apps.core.middleware.ReferralMiddleware kodni sessiyaga yozadi).
  2) Do'st birinchi buyurtmasini berganda — u taklif qilgan mijozga bog'lanadi (attach_referrer).
     Faqat hali buyurtma bermagan yangi mijoz bog'lanadi; o'zini o'zi taklif qilib bo'lmaydi.
  3) Do'stning BIRINCHI buyurtmasi yetkazilganda ikkalasiga ham SiteSettings.referral_bonus so'm keshbek
     (reward_referral, Order._apply_status_effects ichida — bir marta: User.referral_rewarded).
"""
from decimal import Decimal

from django.contrib.auth import get_user_model


def attach_referrer(user, code: str | None) -> bool:
    if not code or user is None or not getattr(user, "is_authenticated", False) or not user.is_customer:
        return False
    if user.referred_by_id or user.referral_code == code:
        return False
    from .models import Order

    if Order.objects.filter(user_id=user.pk).exclude(status=Order.Status.CANCELLED).exists():
        return False  # eski mijoz — taklif faqat yangi mijozlar uchun
    User = get_user_model()
    referrer = User.objects.filter(referral_code=code, role=User.Role.CUSTOMER, is_active=True).exclude(pk=user.pk).first()
    if referrer is None or referrer.referred_by_id == user.pk:
        return False
    User.objects.filter(pk=user.pk, referred_by__isnull=True).update(referred_by=referrer)
    user.referred_by_id = referrer.pk
    return True


def reward_referral(order) -> Decimal:
    """Yetkazilgan buyurtma — do'stning birinchisi bo'lsa ikkalasiga bonus. Berilgan summa (0 — berilmadi)."""
    from apps.core.models import SiteSettings

    if not order.user_id:
        return Decimal(0)
    amount = SiteSettings.load().referral_bonus
    if not amount or amount <= 0:
        return Decimal(0)
    from apps.core.db import atomic_all

    with atomic_all():
        return _reward(order, amount)


def _reward(order, amount) -> Decimal:
    from apps.accounts.models import BonusTransaction

    from .models import Order

    User = get_user_model()
    # Qator qulflanadi: ikki xodim bir vaqtda "Yetkazildi" bosganda bonus ikki marta berilmaydi
    friend = User.objects.select_for_update().filter(pk=order.user_id).first()
    if friend is None or not friend.referred_by_id or friend.referral_rewarded:
        return Decimal(0)
    delivered_before = Order.objects.filter(user_id=friend.pk, status=Order.Status.DELIVERED).exclude(pk=order.pk).exists()
    if delivered_before:
        return Decimal(0)
    referrer = User.objects.filter(pk=friend.referred_by_id, is_active=True).first()
    User.objects.filter(pk=friend.pk).update(referral_rewarded=True)
    BonusTransaction.apply(friend, amount, BonusTransaction.Type.REFERRAL, order=order, comment="Taklif bo'yicha birinchi buyurtma")
    if referrer is not None:
        BonusTransaction.apply(
            referrer, amount, BonusTransaction.Type.REFERRAL, order=order,
            comment=f"Do'st taklif qilindi: {friend.first_name or friend.username}",
        )
    return amount

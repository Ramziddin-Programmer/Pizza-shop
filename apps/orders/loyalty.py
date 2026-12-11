"""
Mijozni rag'batlantirish:
  - har N-yetkazilgan buyurtmada bitta o'rtacha pitsa bepul (SiteSettings.loyalty_every_orders);
  - tug'ilgan kun chegirmasi (User.birth_date ± SiteSettings.birthday_window_days).
"""
from datetime import date, timedelta

from django.utils import timezone

FREE_PIZZA_SIZE_CM = 28  # "o'rtacha" pitsa


def loyalty_status(user, site) -> dict | None:
    """Bepul pitsa hisobi. Mehmon yoki funksiya o'chirilgan bo'lsa — None."""
    from .models import Order, OrderItem

    every = site.loyalty_every_orders
    if not every or user is None or not user.is_authenticated or not user.is_customer:
        return None
    delivered = Order.objects.filter(user=user, status=Order.Status.DELIVERED).count()
    used = (
        OrderItem.objects.filter(is_gift=True, order__user=user)
        .exclude(order__status=Order.Status.CANCELLED)
        .count()
    )
    progress = delivered % every
    return {
        "every": every,
        "delivered": delivered,
        "progress": progress,
        "left": every - progress,
        "available": max(delivered // every - used, 0),
    }


def _birthday_in_year(birth: date, year: int) -> date:
    try:
        return birth.replace(year=year)
    except ValueError:  # 29-fevral, kabisa bo'lmagan yil
        return date(year, 2, 28)


def birthday_active(user, site, today: date | None = None) -> bool:
    """Bugun mijozning tug'ilgan kuni (± oraliq) va chegirma yoqilganmi."""
    if not site.birthday_discount_percent or user is None or not user.is_authenticated:
        return False
    birth = getattr(user, "birth_date", None)
    if not birth:
        return False
    today = today or timezone.localdate()
    window = timedelta(days=site.birthday_window_days)
    # Yil chegarasi: 30-dekabrda tug'ilgan, bugun 1-yanvar — o'tgan yilgi sana ham tekshiriladi
    return any(
        abs(_birthday_in_year(birth, y) - today) <= window for y in (today.year - 1, today.year, today.year + 1)
    )

"""
Kuryer smenalari: "Ishni boshlash" → smena ochiladi, "Ishni tugatish" → yopiladi va natijasi saqlanadi.

Online/Offline o'zgaradigan HAMMA joy (kuryer paneli, kuryer boti, menejer chiqarib yuborishi, xodimni bloklash /
parolini tiklash / lavozimini o'zgartirish) shu yerdagi open_shift / close_shift ni chaqiradi.

Yetkazilgan buyurtma smenaga "yetkazildi" holatiga o'tgan PAYTI bo'yicha tushadi (OrderStatusHistory), updated_at
bo'yicha emas: menejer naqdni keyinroq qabul qilsa ham buyurtma boshqa smenaga ko'chib ketmaydi.
"""
from datetime import timedelta
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.db.models import Sum
from django.utils import timezone

from .models import CourierShift

ZERO = Decimal("0")


def delivered_orders(courier_id: int, start, end=None):
    """Kuryer [start, end) oralig'ida yetkazgan buyurtmalar."""
    from apps.orders.models import Order, OrderStatusHistory

    events = OrderStatusHistory.objects.filter(new_status=Order.Status.DELIVERED, created_at__gte=start)
    if end is not None:
        events = events.filter(created_at__lt=end)
    return Order.objects.filter(
        courier_id=courier_id, status=Order.Status.DELIVERED, pk__in=events.values("order_id"),
    )


def stats(courier_id: int, start, end=None) -> dict:
    from apps.orders.models import Order

    qs = delivered_orders(courier_id, start, end)
    agg = qs.aggregate(revenue=Sum("total"), fees=Sum("delivery_price"), tips=Sum("courier_tip"))
    cash = qs.filter(payment_method=Order.PaymentMethod.CASH).aggregate(s=Sum("total"))["s"] or ZERO
    revenue = agg["revenue"] or ZERO
    return {
        "delivered_count": qs.count(),
        "revenue": revenue,
        "cash": cash,
        "card": revenue - cash,
        "fees": agg["fees"] or ZERO,
        "tips": agg["tips"] or ZERO,
    }


def current_shift(courier_id: int) -> CourierShift | None:
    return CourierShift.objects.filter(courier_id=courier_id, ended_at__isnull=True).first()


def open_shift(user, now=None) -> CourierShift:
    """Ishni boshlash. Ochiq smena bo'lsa — o'shani qaytaradi (ikki marta bosilsa ham bitta smena)."""
    shift = current_shift(user.pk)
    if shift is not None:
        return shift
    try:
        with transaction.atomic():
            return CourierShift.objects.create(courier_id=user.pk, branch_id=user.branch_id, started_at=now or timezone.now())
    except IntegrityError:  # parallel so'rov allaqachon ochib qo'ydi
        return current_shift(user.pk)


def close_shift(user, reason=CourierShift.EndReason.SELF, now=None) -> CourierShift | None:
    """
    Ishni tugatish: smena yopiladi va natijasi saqlanadi. Smena yozuvi yo'q, lekin kuryer Online bo'lgan bo'lsa
    (smenalar tarixi qo'shilishidan oldin ishni boshlagan) — Online bo'lgan paytidan smena tiklanadi.
    """
    now = now or timezone.now()
    shift = current_shift(user.pk)
    if shift is None:
        if not user.is_online:
            return None
        started = user.online_changed_at if user.online_changed_at and user.online_changed_at < now else now
        shift = CourierShift(courier_id=user.pk, branch_id=user.branch_id, started_at=started)
    for key, value in stats(user.pk, shift.started_at, now).items():
        setattr(shift, key, value)
    shift.ended_at, shift.end_reason = now, reason
    shift.save()
    return shift


def live(shift: CourierShift, now=None) -> dict:
    """Ochiq smena natijasi (hozirgacha) — ekranda ko'rsatish uchun."""
    data = stats(shift.courier_id, shift.started_at)
    data["duration"] = shift.duration(now)
    data["earned"] = data["fees"] + data["tips"]
    return data


def hours_minutes(delta: timedelta) -> tuple[int, int]:
    minutes = max(0, int(delta.total_seconds() // 60))
    return divmod(minutes, 60)

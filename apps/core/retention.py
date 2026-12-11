"""
Shaxsiy ma'lumotlarni saqlash muddati (Maxfiylik siyosatida yozilgan muddatlar shu yerda bajariladi).
Scheduler kuniga bir marta chaqiradi (apps/core/management/commands/run_scheduler.py → "retention").

  ORDER_PII_RETENTION_DAYS (365)    — tugagan buyurtmalarda manzil, koordinatalar, podyezd/qavat va izoh tozalanadi.
                                       Profili yo'q (o'chirilgan) mijozning buyurtmasida ism va telefon ham.
                                       Summalar, taomlar va vaqtlar hisob-kitob uchun qoladi.
  EVENT_REQUEST_RETENTION_DAYS (365) — tadbir arizalaridagi ism, telefon, izoh.
  COURIER_GPS_RETENTION_DAYS (7)    — kuryerning oxirgi GPS nuqtasi (faqat ish paytida kerak).
  ACCESS_LOG_RETENTION_DAYS (90)    — kirish jurnallari (IP, brauzer): django-axes AccessLog / AccessFailureLog.
  ABANDONED_CART_RETENTION_DAYS (30) — "tashlab ketilgan savatcha" nusxalari.
"""
from datetime import timedelta

from django.conf import settings
from django.utils import timezone

DELETED_NAME = "O'chirilgan mijoz"


def _days(name: str, default: int) -> int:
    return int(getattr(settings, name, default))


def purge_personal_data(now=None) -> dict:
    from axes.models import AccessFailureLog, AccessLog

    from apps.branches.models import CourierLocation
    from apps.core.models import EventRequest
    from apps.orders.models import AbandonedCart, Order

    now = now or timezone.now()
    done = {}

    cutoff = now - timedelta(days=_days("ORDER_PII_RETENTION_DAYS", 365))
    closed = Order.objects.filter(
        created_at__lt=cutoff, status__in=(Order.Status.DELIVERED, Order.Status.CANCELLED),
    )
    done["orders_address"] = closed.exclude(
        address_text="", address_details="", latitude=None, longitude=None, comment="",
    ).update(address_text="", address_details="", latitude=None, longitude=None, comment="")
    done["orders_contact"] = closed.filter(user__isnull=True).exclude(phone="", customer_name=DELETED_NAME).update(
        customer_name=DELETED_NAME, phone="", telegram_chat_id=None,
    )

    cutoff = now - timedelta(days=_days("EVENT_REQUEST_RETENTION_DAYS", 365))
    done["event_requests"] = EventRequest.objects.filter(created_at__lt=cutoff).exclude(phone="").update(
        name=DELETED_NAME, phone="", comment="", user=None,
    )

    cutoff = now - timedelta(days=_days("COURIER_GPS_RETENTION_DAYS", 7))
    done["courier_gps"] = CourierLocation.objects.filter(updated_at__lt=cutoff).delete()[0]

    cutoff = now - timedelta(days=_days("ACCESS_LOG_RETENTION_DAYS", 90))
    done["access_logs"] = (
        AccessLog.objects.filter(attempt_time__lt=cutoff).delete()[0]
        + AccessFailureLog.objects.filter(attempt_time__lt=cutoff).delete()[0]
    )

    cutoff = now - timedelta(days=_days("ABANDONED_CART_RETENTION_DAYS", 30))
    done["abandoned_carts"] = AbandonedCart.objects.filter(updated_at__lt=cutoff).delete()[0]
    return done

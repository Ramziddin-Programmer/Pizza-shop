"""
Web Push (PWA): buyurtma holati o'zgarganda brauzer / telefonga bildirishnoma.

Sozlash: `python manage.py generate_vapid_keys` → VAPID_PUBLIC_KEY va VAPID_PRIVATE_KEY ni .env ga.
Kalitlar bo'lmasa hech narsa yuborilmaydi (sayt odatdagidek ishlaydi, "Xabar berish" tugmasi ko'rinmaydi).

Order.set_status → transaction.on_commit → notify_order_status(order_id) → fon oqimida yuboriladi.
Brauzer obunani bekor qilgan bo'lsa (HTTP 404 / 410) — PushSubscription o'chiriladi.
"""
import json
import logging

from django.conf import settings
from django.db.models import Q
from django.utils import translation
from django.utils.translation import gettext as _

logger = logging.getLogger(__name__)


def is_configured() -> bool:
    return bool(settings.VAPID_PUBLIC_KEY and settings.VAPID_PRIVATE_KEY)


def send(subscription, payload: dict) -> bool:
    """Bitta obunaga yuboradi. True — yetkazildi."""
    from pywebpush import WebPushException, webpush

    try:
        webpush(
            subscription_info=subscription.as_webpush(),
            data=json.dumps(payload, ensure_ascii=False),
            vapid_private_key=settings.VAPID_PRIVATE_KEY,
            vapid_claims={"sub": settings.VAPID_SUBJECT},
            ttl=3600,
        )
        return True
    except WebPushException as e:
        status = getattr(e.response, "status_code", None)
        if status in (404, 410):
            subscription.delete()  # brauzer obunani bekor qilgan
        else:
            logger.warning("Push yuborilmadi (%s): %s", status, e)
        return False
    except Exception:  # noqa: BLE001 — tarmoq xatosi buyurtma jarayonini to'xtatmasin
        logger.exception("Push yuborishda xato")
        return False


def status_message(order) -> str:
    from apps.orders.models import Order

    s = order.status
    if s == Order.Status.READY:
        return _("Ready — you can pick it up") if order.delivery_type != Order.DeliveryType.DELIVERY else _("Packed and waiting for the courier")
    return {
        Order.Status.ACCEPTED: _("The restaurant has your order"),
        Order.Status.COOKING: _("Our chefs are cooking your pizza"),
        Order.Status.ON_THE_WAY: _("The courier is on the way"),
        Order.Status.DELIVERED: _("Enjoy your meal!"),
        Order.Status.CANCELLED: _("The order was cancelled."),
    }.get(s, order.get_status_display())


def _send_for_order(order_id: int) -> int:
    from apps.orders.models import Order, PushSubscription

    order = Order.objects.filter(pk=order_id).first()
    if order is None or order.status == Order.Status.PENDING_PAYMENT:
        return 0
    from apps.orders.views import private_track_path

    cond = Q(order_id=order.pk)
    if order.user_id:
        cond |= Q(user_id=order.user_id, order__isnull=True)
    sent, seen = 0, set()
    for sub in PushSubscription.objects.filter(cond).order_by("-created_at"):
        if sub.endpoint in seen:
            continue
        seen.add(sub.endpoint)
        with translation.override(sub.language or "uz"):
            payload = {
                "title": _("Order #%(id)s") % {"id": order.pk},
                "body": status_message(order),
                "url": private_track_path(order),  # egasining kaliti bilan
                "tag": f"order-{order.pk}",
            }
        sent += send(sub, payload)
    return sent


def notify_order_status(order_id: int) -> None:
    if not is_configured():
        return
    from .telegram import run_in_background

    run_in_background(_send_for_order, order_id)

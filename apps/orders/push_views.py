"""PWA push obunasi: kuzatuv sahifasidagi / kabinetdagi "🔔 Xabar berish" (static/js/app.js → Alpine.store('push'))."""
import json

from django.http import JsonResponse
from django.utils.translation import get_language
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from apps.core.ratelimit import ratelimit

from .models import Order, PushSubscription
from .views import owns_order


def _payload(request) -> dict:
    try:
        data = json.loads(request.body or b"{}")
    except (ValueError, UnicodeDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


@require_POST
@ratelimit("push", limit=20, window=60)
def push_subscribe_view(request):
    """{subscription: {endpoint, keys: {p256dh, auth}}, order: public_id?} — mehmon faqat o'z buyurtmasiga."""
    from apps.notifications.push import is_configured

    if not is_configured():
        return JsonResponse({"ok": False, "errors": {"form": _("Notifications are not available.")}}, status=400)
    data = _payload(request)
    sub = data.get("subscription") if isinstance(data.get("subscription"), dict) else {}
    keys = sub.get("keys") if isinstance(sub.get("keys"), dict) else {}
    endpoint = str(sub.get("endpoint") or "")
    if not endpoint.startswith("https://") or len(endpoint) > 600 or not keys.get("p256dh") or not keys.get("auth"):
        return JsonResponse({"ok": False, "errors": {"form": _("Invalid subscription.")}}, status=400)

    user = request.user if request.user.is_authenticated and request.user.is_customer else None
    order = None
    if data.get("order"):
        order = Order.objects.filter(public_id=data["order"]).first() if _is_uuid(data["order"]) else None
        if order is None or not owns_order(request, order):
            return JsonResponse({"ok": False, "errors": {"form": _("Order not found.")}}, status=404)
        if user and order.user_id == user.pk:
            order = None  # kirgan mijoz — barcha buyurtmalariga bitta obuna
    if user is None and order is None:
        return JsonResponse({"ok": False, "errors": {"form": _("Log in or open your order.")}}, status=400)

    PushSubscription.objects.update_or_create(
        endpoint=endpoint, user=user if order is None else None, order=order,
        defaults={"p256dh": str(keys["p256dh"])[:200], "auth": str(keys["auth"])[:100], "language": (get_language() or "uz")[:2]},
    )
    return JsonResponse({"ok": True, "message": _("We will notify you when the order status changes.")})


@require_POST
def push_unsubscribe_view(request):
    endpoint = str(_payload(request).get("endpoint") or "")
    if endpoint:
        PushSubscription.objects.filter(endpoint=endpoint).delete()
    return JsonResponse({"ok": True})


def _is_uuid(value) -> bool:
    import uuid

    try:
        uuid.UUID(str(value))
        return True
    except ValueError:
        return False

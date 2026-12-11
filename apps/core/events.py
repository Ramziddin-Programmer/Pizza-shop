"""Tadbir arizasi ("Free coffee for 3 pizza" va h.k.): bazaga yoziladi va Telegram admin guruhiga yuboriladi."""
import html
import json

from django.core.cache import cache
from django.http import JsonResponse
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from apps.accounts.backends import normalize_phone
from apps.notifications import telegram

from .models import Event, EventRequest

RATE_LIMIT = 5  # bir IP dan soatiga


def _client_ip(request) -> str:
    return (request.META.get("HTTP_X_FORWARDED_FOR", "").split(",")[0].strip() or request.META.get("REMOTE_ADDR", ""))


@require_POST
def event_request_view(request):
    try:
        data = json.loads(request.body or b"{}")
    except (ValueError, UnicodeDecodeError):
        data = {}
    event = Event.objects.filter(pk=data.get("event") if str(data.get("event", "")).isdigit() else None, is_active=True, accepts_requests=True).first()
    if event is None:
        return JsonResponse({"ok": False, "errors": {"form": _("This event is not available.")}}, status=404)
    errors = {}
    name = str(data.get("name") or "").strip()[:100]
    phone = normalize_phone(str(data.get("phone") or ""))
    if not name:
        errors["name"] = _("Enter your name")
    if not phone:
        errors["phone"] = _("Use the format +998 90 123 45 67")
    try:
        people = max(1, min(int(data.get("people") or 1), 50))
    except (TypeError, ValueError):
        people = 1
    if errors:
        return JsonResponse({"ok": False, "errors": errors}, status=400)

    key = f"event-req:{_client_ip(request)}"
    if cache.get(key, 0) >= RATE_LIMIT:
        return JsonResponse({"ok": False, "errors": {"form": _("Too many requests. Please try again later.")}}, status=429)
    cache.set(key, cache.get(key, 0) + 1, 3600)

    req = EventRequest.objects.create(
        event=event, name=name, phone=phone, people=people, comment=str(data.get("comment") or "").strip()[:300],
        user=request.user if request.user.is_authenticated else None,
    )
    e = html.escape
    telegram.notify_staff(
        f"🎉 <b>Tadbirga ariza #{req.pk}</b>\n📌 {e(event.title)}\n👤 {e(req.name)}, {e(req.phone)}\n👥 {req.people} kishi"
        + (f"\n💬 {e(req.comment)}" if req.comment else "")
    )
    return JsonResponse({"ok": True}, status=201)

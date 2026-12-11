import logging
from decimal import Decimal

from django.db import models

from .context import client_ip, get_request
from .models import AuditLog

logger = logging.getLogger(__name__)


def _plain(value):
    """JSON ga yoziladigan ko'rinish: Decimal, sana, model, fayl → matn."""
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, Decimal):
        # 79000.00 → "79000", 12.50 → "12.5" (7.9E+4 ko'rinishida emas)
        return str(int(value)) if value == value.to_integral_value() else format(value.normalize(), "f")
    if isinstance(value, models.Model):
        return str(value)
    if isinstance(value, (list, tuple, set)):
        return [_plain(v) for v in value]
    if hasattr(value, "name") and hasattr(value, "url"):  # FieldFile
        return value.name or ""
    return str(value)


def diff(old: dict, new: dict) -> dict:
    """{"price": [old, new]} — faqat o'zgargan maydonlar."""
    out = {}
    for key in new:
        a, b = _plain(old.get(key)), _plain(new.get(key))
        if a != b:
            out[key] = [a, b]
    return out


ANONYMOUS = object()  # log_action(actor=ANONYMOUS): so'rovdagi foydalanuvchini ham olmaslik (masalan, login_failed)


def log_action(action, obj=None, *, changes=None, note="", actor=None, request=None, object_repr=None):
    """
    Audit Log'ga yozadi. Xato bo'lsa asosiy amalni buzmaydi (faqat logga yoziladi).

        log_action(AuditLog.Action.UPDATE, product, changes={"price": [79000, 85000]})
    """
    request = request or get_request()
    if actor is ANONYMOUS:
        actor = None
    elif actor is None and request is not None:
        user = getattr(request, "user", None)
        actor = user if user is not None and user.is_authenticated else None
    try:
        return AuditLog.objects.create(
            actor=actor,
            actor_repr=(getattr(actor, "display_name", "") or str(actor or ""))[:150] if actor else "",
            actor_role=getattr(actor, "role", "") or "",
            action=action,
            object_type=obj._meta.label_lower if obj is not None else "",
            object_id=str(obj.pk) if obj is not None and obj.pk is not None else "",
            object_repr=(object_repr or (str(obj) if obj is not None else ""))[:255],
            changes={k: [_plain(v[0]), _plain(v[1])] for k, v in (changes or {}).items()},
            note=note[:255],
            ip=client_ip(request),
            user_agent=(request.META.get("HTTP_USER_AGENT", "") if request else "")[:255],
        )
    except Exception:  # noqa: BLE001
        logger.exception("Audit Log yozib bo'lmadi: %s %s", action, obj)
        return None

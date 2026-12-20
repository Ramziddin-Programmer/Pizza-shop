"""
So'rovlar sonini cheklash (rate limiting) — Django keshi orqali (productionda Redis: barcha workerlar uchun umumiy).

    @ratelimit("place", limit=10, window=60)          # bitta IP dan daqiqasiga 10 ta buyurtma
    def place_order_view(request): ...

Limitdan oshsa — 429 va JSON xato ({"ok": false, "errors": {"form": ...}}), frontend uni toast qilib ko'rsatadi.
"""
from functools import wraps

from django.conf import settings
from django.core.cache import cache
from django.http import JsonResponse
from django.utils.translation import gettext as _


def client_ip(request) -> str:
    """
    Rate-limit uchun mijoz IP si. CLIENT_IP_HEADER (masalan Cloudflare: HTTP_CF_CONNECTING_IP) berilgan bo'lsa — o'sha
    (aks holda Cloudflare ortida hamma mijoz bitta edge-IP "savatiga" tushib, bir-birini bloklardi);
    bo'lmasa — X-Forwarded-For ning birinchi qiymati (Caddy uni haqiqiy IP bilan almashtiradi).
    """
    header = getattr(settings, "CLIENT_IP_HEADER", "")
    if header and request.META.get(header):
        return trusted_client_ip(request)
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
    if forwarded:
        return forwarded.split(",")[0].strip()[:45]
    return (request.META.get("REMOTE_ADDR") or "unknown")[:45]


def trusted_client_ip(request) -> str:
    """
    Soxtalashtirib bo'lmaydigan mijoz IP si (login urinishlarini cheklash — django-axes uchun).

    - Odatda REMOTE_ADDR: serverda Caddy soxta X-Forwarded-For ni haqiqiy IP bilan almashtiradi (deploy/Caddyfile),
      daphne --proxy-headers uni REMOTE_ADDR ga yozadi.
    - CLIENT_IP_HEADER (.env) berilsa — o'sha sarlavha, masalan Cloudflare orqasida HTTP_CF_CONNECTING_IP
      (Cloudflare uni o'zi qo'yadi, mijoz yuborganini almashtiradi).
    """
    header = getattr(settings, "CLIENT_IP_HEADER", "")
    if header:
        value = (request.META.get(header) or "").split(",")[0].strip()
        if value:
            return value[:45]
    return (request.META.get("REMOTE_ADDR") or "unknown")[:45]


def axes_username(request, credentials=None) -> str | None:
    """
    django-axes uchun login nomi. Sayt kirish oynasi uni "identifier" maydonida, Django admin esa "username" da
    yuboradi. Faqat AXES_USERNAME_FORM_FIELD ga qaralsa admin urinishlarida login None bo'lib qolardi va blok
    to'g'ri parolni to'xtatmasdi (parolni taxmin qilish davom etaverardi).
    """
    for source in (credentials or {}, getattr(request, "POST", {}) or {}):
        for key in ("identifier", "username"):
            value = source.get(key)
            if value:
                return str(value).strip().lower()[:254]
    return None


def hit(key: str, limit: int, window: int) -> bool:
    """Hisoblagichni oshiradi. True — ruxsat, False — limit tugagan."""
    if not getattr(settings, "RATELIMIT_ENABLED", True):
        return True
    full = f"rl:{key}"
    if cache.add(full, 1, timeout=window):
        return True
    try:
        count = cache.incr(full)
    except ValueError:  # kalit shu orada muddati tugab o'chdi
        cache.add(full, 1, timeout=window)
        return True
    return count <= limit


def too_many() -> JsonResponse:
    return JsonResponse(
        {"ok": False, "errors": {"form": _("Too many requests. Please wait a minute and try again.")}}, status=429
    )


def ratelimit(scope: str, *, limit: int, window: int = 60):
    """Har bir IP uchun `window` soniyada `limit` ta so'rov."""

    def decorator(view):
        @wraps(view)
        def wrapped(request, *args, **kwargs):
            if not hit(f"{scope}:{client_ip(request)}", limit, window):
                return too_many()
            return view(request, *args, **kwargs)

        return wrapped

    return decorator

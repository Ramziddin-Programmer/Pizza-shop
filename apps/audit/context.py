"""Joriy so'rov ma'lumotlari (kim, IP, brauzer) — modellar va servislardan request uzatmasdan olish uchun."""
from contextvars import ContextVar

_current = ContextVar("audit_request", default=None)


def set_request(request):
    return _current.set(request)


def reset_request(token):
    _current.reset(token)


def get_request():
    return _current.get()


def client_ip(request):
    if request is None:
        return None
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR")
    # Nginx orqasida: birinchi IP — mijozniki (SECURE_PROXY_SSL_HEADER bilan birga sozlanadi)
    ip = forwarded.split(",")[0].strip() if forwarded else request.META.get("REMOTE_ADDR")
    return ip or None

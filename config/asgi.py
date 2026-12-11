"""
ASGI: oddiy HTTP (Django) + WebSocket (Django Channels).

    ws(s)://<sayt>/ws/staff/  — xodim panellari (Oshxona / Menejer / Kuryer) uchun real-time hodisalar.

Ishga tushirish: lokal — `python manage.py runserver` (daphne), serverda — `daphne config.asgi:application`.
"""
import os

from django.core.asgi import get_asgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django_asgi_app = get_asgi_application()  # Django sozlanishi WebSocket importlaridan oldin

from channels.auth import AuthMiddlewareStack  # noqa: E402
from channels.routing import ProtocolTypeRouter, URLRouter  # noqa: E402
from channels.security.websocket import AllowedHostsOriginValidator  # noqa: E402
from django.urls import path  # noqa: E402

from apps.dashboard.consumers import StaffConsumer  # noqa: E402

application = ProtocolTypeRouter({
    "http": django_asgi_app,
    "websocket": AllowedHostsOriginValidator(AuthMiddlewareStack(URLRouter([
        path("ws/staff/", StaffConsumer.as_asgi()),
    ]))),
})

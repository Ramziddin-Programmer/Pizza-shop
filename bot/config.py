"""
Bot sozlamalari. Hammasi .env dan (config/settings.py orqali) o'qiladi — kod ichida hech qanday kalit yo'q:
TELEGRAM_BOT_TOKEN, TELEGRAM_ADMIN_CHAT_ID, WEBAPP_URL.
"""
from urllib.parse import urlparse

from django.conf import settings


def token() -> str:
    return (settings.TELEGRAM_BOT_TOKEN or "").strip()


def admin_chat_id() -> int | None:
    try:
        return int(settings.TELEGRAM_ADMIN_CHAT_ID)
    except (TypeError, ValueError):
        return None


def webapp_url() -> str | None:
    """Telegram Web App faqat HTTPS manzilni ochadi. Namuna (example.com) yoki http bo'lsa — None."""
    url = (settings.WEBAPP_URL or "").strip()
    parsed = urlparse(url)
    if parsed.scheme != "https" or not parsed.hostname or parsed.hostname.endswith("example.com"):
        return None
    # Faqat domen yozilgan bo'lsa (https://xxx.trycloudflare.com) — Mini App kirish nuqtasi /webapp/
    if parsed.path in ("", "/"):
        url = parsed._replace(path="/webapp/").geturl()
    return url


def courier_token() -> str:
    """Alohida kuryer boti (bot/courier_bot.py): TELEGRAM_COURIER_BOT_TOKEN."""
    return (getattr(settings, "TELEGRAM_COURIER_BOT_TOKEN", "") or "").strip()


def courier_username() -> str:
    return (getattr(settings, "TELEGRAM_COURIER_BOT_USERNAME", "") or "").strip().lstrip("@")

"""
"Telegram orqali kirish" (bot havolasi bilan) — kod yozmasdan, bepul, raqam Telegram tomonidan tasdiqlangan:

  1) Sayt:  POST /auth/telegram/link/start/  → bir martalik token, havola t.me/<bot>?start=login_<token>
            (token sessiyaga yoziladi: faqat shu brauzer kira oladi);
  2) Bot:   /start login_<token> → mijoz "Raqamni ulashish" ni bosadi (yoki raqami allaqachon tasdiqlangan) →
            complete(token, user) — token "tayyor" deb belgilanadi;
  3) Sayt:  GET /auth/telegram/link/poll/ (har 2 s) → token tayyor bo'lsa — shu sessiyada login.

Sayt va bot alohida jarayonlar — holat umumiy keshda (productionda Redis).
"""
import secrets

from django.core.cache import cache

TTL = 10 * 60
PREFIX = "login_"
SESSION_KEY = "tg_link_token"


def _key(token: str) -> str:
    return f"tglink:{token}"


def _user_key(tg_id: int) -> str:
    return f"tglink:tg:{tg_id}"


def start(request) -> str:
    token = secrets.token_urlsafe(18)
    cache.set(_key(token), {"user": None}, timeout=TTL)
    request.session[SESSION_KEY] = token
    return token


def is_pending(token: str) -> bool:
    entry = cache.get(_key(token))
    return bool(entry) and entry.get("user") is None


def remember_for_telegram(tg_id: int, token: str) -> None:
    """Bot: mijoz raqamini ulashishini kutamiz — qaysi token uchun ekanini eslab qolamiz."""
    cache.set(_user_key(tg_id), token, timeout=TTL)


def pop_for_telegram(tg_id: int) -> str | None:
    token = cache.get(_user_key(tg_id))
    if token:
        cache.delete(_user_key(tg_id))
    return token


def complete(token: str, user) -> bool:
    """Bot: token egasi aniqlandi (raqami Telegram'da tasdiqlangan mijoz). True — sayt endi kira oladi."""
    if not token or not is_pending(token) or not user.phone or not user.phone_verified_at:
        return False
    cache.set(_key(token), {"user": user.pk}, timeout=TTL)
    return True


def consume(request):
    """Sayt: shu sessiya tokeni tayyor bo'lsa — foydalanuvchi (token o'chiriladi), aks holda None."""
    from .models import User

    token = request.session.get(SESSION_KEY)
    entry = cache.get(_key(token)) if token else None
    if not entry or not entry.get("user"):
        return None
    cache.delete(_key(token))
    request.session.pop(SESSION_KEY, None)
    return User.objects.filter(pk=entry["user"]).first()

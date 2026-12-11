"""
Monitoring: nosozliklar haqida Telegram ogohlantirishlari va jarayonlarning "tirikligi" (heartbeat).

1. TelegramAlertHandler — ERROR/CRITICAL loglar TELEGRAM_ALERT_CHAT_ID ga boradi (Sentry'ga qo'shimcha yoki
   Sentry sozlanmagan bo'lsa uning o'rniga). Bir xil xato 10 daqiqada bir martadan ko'p yuborilmaydi.
2. Heartbeat — web'dan tashqari jarayonlar (bot, courierbot, scheduler) har daqiqada keshga "tirikman" deb yozadi.
   - scheduler `watchdog` vazifasi: bot jim qolsa — Telegram ogohlantirish, tiklansa — "tiklandi" xabari;
   - /healthz/?deep=1 — tashqi uptime monitor (UptimeRobot, Better Stack) uchun: jarayonlardan biri jim
     bo'lsa 503 qaytaradi. Oddiy /healthz/ (Docker healthcheck) faqat web, baza va keshni tekshiradi.
   Heartbeat faqat umumiy keshda (Redis) ma'noli: lokal xotira keshi har jarayonda alohida — u holda tekshiruv o'tkazib yuboriladi.

Butun server o'chib qolsa, bu yerdagi hech narsa xabar bera olmaydi — buning uchun tashqi uptime monitor kerak (docs/DEPLOY.md).
"""
import hashlib
import html
import logging
import threading
import time
from pathlib import Path

from django.conf import settings

HEARTBEAT_TTL = 3600  # kesh kaliti shuncha soniya saqlanadi (jim jarayonning "oxirgi signal" vaqti ko'rinib tursin)
STALE_AFTER = 5 * 60  # shuncha soniya signal bo'lmasa — jarayon ishlamayapti deb hisoblanadi
ALERT_THROTTLE = 10 * 60  # bir xil xato haqida qayta ogohlantirish oralig'i
DOWN_REPEAT = 30 * 60  # "ishlamayapti" ogohlantirishi shu oraliqda takrorlanadi

# Xabar yuborishda xato chiqsa, u ham logga tushadi — handler o'zini o'zi chaqirib ketmasligi uchun
_local = threading.local()
# Skanerlar keltiradigan shovqin: Telegramga yuborilmaydi (logda qoladi)
IGNORED_LOGGERS = ("django.security.DisallowedHost",)


def alert_chat_id() -> str:
    return str(getattr(settings, "TELEGRAM_ALERT_CHAT_ID", "") or "").strip()


def alerts_enabled() -> bool:
    from apps.notifications import telegram

    return bool(alert_chat_id()) and telegram.is_configured()


def shared_cache() -> bool:
    """Kesh barcha jarayonlar uchun umumiymi (Redis)? Lokal xotira keshida heartbeat'ni boshqa jarayon ko'rmaydi."""
    return "locmem" not in settings.CACHES["default"]["BACKEND"].lower()


def _first_time(key: str, ttl: int) -> bool:
    """Kalit shu ttl ichida birinchi marta ko'rilyaptimi (atomar: cache.add)."""
    from django.core.cache import cache

    try:
        return cache.add(f"alert:{key}", 1, ttl)
    except Exception:  # noqa: BLE001 — kesh ishlamasa ham ogohlantirish yo'qolmasin
        return True


def send_alert(text: str, *, key: str | None = None, ttl: int = ALERT_THROTTLE) -> bool:
    """
    Ogohlantirishni fon oqimida yuboradi. key berilsa — ttl ichida takrorlanmaydi.
    True — navbatga qo'yildi; False — sozlanmagan yoki yaqinda yuborilgan.
    """
    if not alerts_enabled():
        return False
    if key and not _first_time(key, ttl):
        return False
    site = getattr(settings, "SITE_URL", "") or ""
    header = f"🖥 <b>PizzaShop</b>{' · ' + html.escape(site) if site else ''}\n"
    threading.Thread(target=_deliver, args=(header + text,), daemon=True).start()
    return True


def _deliver(text: str):
    from apps.notifications import telegram

    _local.busy = True
    try:
        telegram.send_message(alert_chat_id(), text[:4000])
    except Exception:  # noqa: BLE001 — Telegram ishlamasa, qilib bo'ladigan narsa yo'q (xato baribir logda)
        pass
    finally:
        _local.busy = False


class TelegramAlertHandler(logging.Handler):
    """LOGGING dagi handler: ERROR va undan yuqori yozuvlar → Telegram (TELEGRAM_ALERT_CHAT_ID)."""

    def __init__(self, level=logging.ERROR):
        super().__init__(level)

    def emit(self, record: logging.LogRecord):
        if getattr(_local, "busy", False) or record.name in IGNORED_LOGGERS:
            return
        _local.busy = True
        try:
            if not alerts_enabled():
                return
            exc_name = record.exc_info[0].__name__ if record.exc_info and record.exc_info[0] else ""
            exc_text = str(record.exc_info[1])[:300] if record.exc_info and record.exc_info[1] else ""
            key = hashlib.sha1(f"{record.name}:{record.pathname}:{record.lineno}:{exc_name}".encode()).hexdigest()
            message = record.getMessage()[:600]
            text = f"🚨 <b>{html.escape(record.levelname)}</b> · <code>{html.escape(record.name)}</code>\n{html.escape(message)}"
            if exc_name:
                text += f"\n<code>{html.escape(exc_name)}: {html.escape(exc_text)}</code>"
            text += f"\n📄 {html.escape(Path(record.pathname).name)}:{record.lineno}"
            send_alert(text, key=key)
        except Exception:  # noqa: BLE001 — log handler hech qachon dasturni yiqitmasin
            pass
        finally:
            _local.busy = False


# ---------------------------------------------------------------- heartbeat


def beat(name: str):
    """Jarayon "tirikman" deb belgi qo'yadi (bot, courierbot, scheduler)."""
    from django.core.cache import cache

    try:
        cache.set(f"hb:{name}", int(time.time()), HEARTBEAT_TTL)
    except Exception:  # noqa: BLE001 — kesh vaqtincha ishlamasa jarayon to'xtamasin
        pass


def last_beat(name: str) -> int | None:
    from django.core.cache import cache

    try:
        return cache.get(f"hb:{name}")
    except Exception:  # noqa: BLE001
        return None


def monitored_processes() -> list[str]:
    """Qaysi jarayonlar ishlashi kerak: tokeni bor botlar va scheduler."""
    names = ["scheduler"]
    if settings.TELEGRAM_BOT_TOKEN:
        names.append("bot")
    if settings.TELEGRAM_COURIER_BOT_TOKEN:
        names.append("courierbot")
    return names


def process_status(now: float | None = None) -> dict[str, str]:
    """{"bot": "ok" | "stale"}. Kesh umumiy bo'lmasa — bo'sh lug'at (tekshirib bo'lmaydi)."""
    if not shared_cache():
        return {}
    now = now or time.time()
    result = {}
    for name in monitored_processes():
        ts = last_beat(name)
        result[name] = "ok" if ts and now - ts <= STALE_AFTER else "stale"
    return result


PROCESS_LABELS = {
    "bot": "Mijozlar Telegram boti (python -m bot)",
    "courierbot": "Kuryer boti (manage.py runcourierbot)",
    "scheduler": "Fon vazifalari (manage.py run_scheduler)",
}


def watchdog(now: float | None = None) -> dict[str, str]:
    """
    Scheduler har daqiqada chaqiradi: jim qolgan jarayon haqida ogohlantiradi, tiklanganini ham xabar qiladi.
    Scheduler o'zini tekshirmaydi (ishlab turibdi) — uning to'xtaganini /healthz/?deep=1 ko'rsatadi.
    """
    from django.core.cache import cache

    status = process_status(now)
    now = now or time.time()
    for name, state in status.items():
        if name == "scheduler":
            continue
        down_key = f"down:{name}"
        label = html.escape(PROCESS_LABELS.get(name, name))
        if state == "stale":
            cache.set(down_key, 1, None)
            ts = last_beat(name)
            ago = f"{int((now - ts) // 60)} daqiqa oldin" if ts else "1 soatdan ko'proq oldin"
            send_alert(f"⚠️ <b>{label}</b> ishlamayapti.\nOxirgi signal: {ago}.", key=f"proc-down:{name}", ttl=DOWN_REPEAT)
        elif cache.get(down_key):
            cache.delete(down_key)
            cache.delete(f"alert:proc-down:{name}")
            send_alert(f"✅ <b>{label}</b> qayta ishlayapti.")
    return status

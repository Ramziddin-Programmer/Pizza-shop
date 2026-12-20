"""
Fon vazifalari (cron / Celery beat o'rniga yengil rejalashtiruvchi). Docker'da alohida `scheduler` servisi bo'lib ishlaydi:

    python manage.py run_scheduler           # cheksiz sikl
    python manage.py run_scheduler --once    # hamma vazifani bir marta bajarib chiqadi (cron uchun)

Vazifalar:
  - har daqiqada: kuryersiz kutib turgan yetkazish buyurtmalarini bo'sh kuryerlarga biriktirish;
  - har 30 soniyada: kuryer vaqtida "Qabul qilaman" bosmagan buyurtmalar keyingi kuryerga o'tadi;
  - har daqiqada: lokatsiyasi uzoq yangilanmagan kuryerlar Offline, jonli lokatsiyasi tugayotganlarga eslatma;
  - har 5 daqiqada: uzoq vaqt to'lanmagan onlayn buyurtmalarni bekor qilish (bonus va promokod qaytadi);
  - har 10 daqiqada: uzoq vaqt yopilmagan (osilib qolgan) buyurtmalar haqida menejerlarga Telegram ogohlantirish;
  - har kuni: eskirgan sessiyalar va eski push obunalarini tozalash;
  - har daqiqada: bot va kuryer boti tirikmi (heartbeat) — jim qolsa Telegram ogohlantirish (apps/core/monitoring.py);
  - har kuni: shaxsiy ma'lumotlarni saqlash muddati (apps/core/retention.py — eski manzillar, GPS, kirish jurnallari).

Har bir vazifa xatosi logga yoziladi (Sentry ham oladi), qolganlari ishlashda davom etadi.
Tirikligi: har siklda `/tmp/scheduler-heartbeat` (yoki tizimning temp papkasi) yangilanadi — Docker healthcheck uni tekshiradi.
"""
import logging
import tempfile
import time
from pathlib import Path

from django.core.management import call_command
from django.core.management.base import BaseCommand

from apps.core.monitoring import beat

logger = logging.getLogger("apps.scheduler")
HEARTBEAT = Path(tempfile.gettempdir()) / "scheduler-heartbeat"


def cancel_unpaid():
    call_command("cancel_unpaid_orders", minutes=30, verbosity=0)


def alert_stale():
    call_command("alert_stale_orders", verbosity=0)


def assign_waiting_orders():
    from apps.branches.services import assign_all_waiting

    n = assign_all_waiting()
    if n:
        logger.info("Kutib turgan %s ta buyurtma kuryerlarga biriktirildi", n)


def courier_accept_timeouts():
    from apps.branches.services import expire_unaccepted

    n = expire_unaccepted()
    if n:
        logger.info("Qabul qilinmagan %s ta buyurtma boshqa kuryerga o'tkazildi", n)


def courier_presence():
    from apps.branches.services import mark_stale_couriers_offline, remind_live_location

    n = mark_stale_couriers_offline()
    if n:
        logger.info("Lokatsiyasi yangilanmagan %s ta kuryer Offline qilindi", n)
    remind_live_location()


def clear_sessions():
    call_command("clearsessions")


def cleanup():
    from datetime import timedelta

    from django.utils import timezone

    from apps.orders.models import PushSubscription

    PushSubscription.objects.filter(order__isnull=False, created_at__lt=timezone.now() - timedelta(days=7)).delete()


def retention():
    from apps.core.retention import purge_personal_data

    done = purge_personal_data()
    if any(done.values()):
        logger.info("Saqlash muddati o'tgan ma'lumotlar tozalandi: %s", done)


def watchdog():
    from apps.core.monitoring import watchdog as check_processes

    check_processes()


# (nomi, har necha soniyada, funksiya)
JOBS = [
    ("watchdog", 60, watchdog),
    ("cancel_unpaid_orders", 5 * 60, cancel_unpaid),
    ("alert_stale_orders", 10 * 60, alert_stale),
    ("courier_accept_timeouts", 30, courier_accept_timeouts),
    ("assign_waiting", 60, assign_waiting_orders),
    ("courier_presence", 60, courier_presence),
    ("clearsessions", 24 * 3600, clear_sessions),
    ("cleanup", 24 * 3600, cleanup),
    ("retention", 24 * 3600, retention),
]


class Command(BaseCommand):
    help = "Fon vazifalarini muntazam bajaradi (to'lanmagan buyurtmalar, sessiyalar, tozalash)"

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true", help="Hammasini bir marta bajarib chiqish")
        parser.add_argument("--tick", type=int, default=30, help="Sikl oralig'i, soniya (default: 30)")

    def handle(self, *args, once=False, tick=30, **options):
        last_run: dict[str, float] = {}
        self.stdout.write(self.style.SUCCESS(f"Scheduler ishga tushdi: {', '.join(j[0] for j in JOBS)}"))
        while True:
            now = time.monotonic()
            for name, every, fn in JOBS:
                if not once and now - last_run.get(name, -every) < every:
                    continue
                last_run[name] = now
                try:
                    fn()
                except Exception:  # noqa: BLE001 — bitta vazifa xatosi butun schedulerni to'xtatmasin
                    logger.exception("Scheduler: %s vazifasi xato bilan tugadi", name)
                finally:
                    from django.db import close_old_connections

                    close_old_connections()
            try:
                HEARTBEAT.write_text(str(int(time.time())))
            except OSError:
                pass
            beat("scheduler")
            if once:
                return
            time.sleep(max(tick, 5))

"""
Osilib qolgan buyurtmalar: Order.STALE_ALERT_HOURS soatdan beri yopilmagan (Qabul qilindi / Tayyorlanmoqda /
Tayyor / Yo'lda) buyurtmalar haqida filial menejerlari va admin guruhiga Telegram orqali ogohlantirish yuboradi.
Har bir buyurtma uchun — bir marta (Order.stale_alerted_at). Buyurtma avtomatik yopilmaydi: "Yetkazildi" keshbek va
kassa hisobiga, "Bekor qilindi" bonus qaytarishga ta'sir qiladi — qaysi biri to'g'riligini menejer hal qiladi.

    python manage.py alert_stale_orders              # Order.STALE_ALERT_HOURS (3 soat)dan eskilari
    python manage.py alert_stale_orders --hours 6
    python manage.py alert_stale_orders --dry-run    # faqat ro'yxat

run_scheduler har 10 daqiqada chaqiradi.
"""
from collections import defaultdict
from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.notifications import telegram
from apps.orders.models import Order

ACTIVE = (Order.Status.ACCEPTED, Order.Status.COOKING, Order.Status.READY, Order.Status.ON_THE_WAY)


def stale_orders(hours: int):
    cutoff = timezone.now() - timedelta(hours=max(hours, 1))
    return Order.objects.filter(status__in=ACTIVE, created_at__lt=cutoff, stale_alerted_at__isnull=True).order_by("pk")


def alert_text(orders) -> str:
    lines = [f"⏰ <b>Osilib qolgan buyurtmalar: {len(orders)} ta</b>",
             "Uzoq vaqtdan beri yopilmagan. Tekshirib, «Yetkazildi» yoki «Bekor qilish» (sabab bilan) qiling:"]
    for o in orders[:20]:
        hours = int((timezone.now() - o.created_at).total_seconds() // 3600)
        age = f"{hours // 24} kun {hours % 24} soat" if hours >= 24 else f"{hours} soat"
        lines.append(f"• #{o.pk} · {o.get_status_display()} · {age} · {o.customer_name or o.phone}")
    if len(orders) > 20:
        lines.append(f"… yana {len(orders) - 20} ta — Buyurtmalar doskasida")
    return "\n".join(lines)


class Command(BaseCommand):
    help = "Uzoq vaqt yopilmagan buyurtmalar haqida menejerlarni Telegram orqali ogohlantiradi (bir marta)"

    def add_arguments(self, parser):
        parser.add_argument("--hours", type=int, default=Order.STALE_ALERT_HOURS,
                            help=f"Shuncha soatdan eski ochiq buyurtmalar (default: {Order.STALE_ALERT_HOURS})")
        parser.add_argument("--dry-run", action="store_true", help="Faqat ko'rsatish, xabar yubormaslik")

    def handle(self, *args, hours, dry_run, **options):
        orders = list(stale_orders(hours))
        if dry_run:
            for o in orders:
                self.stdout.write(f"#{o.pk} {o.get_status_display()} {o.created_at:%d.%m %H:%M}")
            self.stdout.write(f"Jami: {len(orders)} ta (dry-run)")
            return
        by_branch = defaultdict(list)
        for o in orders:
            by_branch[o.branch_id].append(o)
        for branch_id, group in by_branch.items():
            telegram.notify_branch_staff(branch_id, alert_text(group))
        if orders:
            Order.objects.filter(pk__in=[o.pk for o in orders]).update(stale_alerted_at=timezone.now())
        self.stdout.write(self.style.SUCCESS(f"Ogohlantirildi: {len(orders)} ta buyurtma"))

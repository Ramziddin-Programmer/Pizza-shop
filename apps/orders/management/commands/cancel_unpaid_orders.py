"""
Onlayn to'lov kutilayotgan, lekin uzoq vaqt to'lanmagan buyurtmalarni bekor qiladi.

Bekor qilish Order.set_status orqali: mijozning bonus ballari qaytadi, promokod limiti bo'shaydi,
mijozga va admin guruhiga Telegram xabari boradi.

    python manage.py cancel_unpaid_orders              # 30 daqiqadan eskilari
    python manage.py cancel_unpaid_orders --minutes 60
    python manage.py cancel_unpaid_orders --dry-run    # faqat ro'yxat, hech narsa o'zgarmaydi

Muntazam ishlashi uchun Windows Task Scheduler (yoki serverda cron) har 10 daqiqada chaqirishi kerak.
"""
from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.orders.models import Order


class Command(BaseCommand):
    help = "Uzoq vaqt to'lanmagan (To'lov kutilmoqda) buyurtmalarni bekor qiladi va bonusni qaytaradi"

    def add_arguments(self, parser):
        parser.add_argument("--minutes", type=int, default=30, help="Shuncha daqiqadan eski buyurtmalar (default: 30)")
        parser.add_argument("--dry-run", action="store_true", help="Faqat ko'rsatish, bekor qilmaslik")

    def handle(self, *args, minutes, dry_run, **options):
        cutoff = timezone.now() - timedelta(minutes=max(minutes, 1))
        orders = Order.objects.filter(
            status=Order.Status.PENDING_PAYMENT,
            payment_status=Order.PaymentStatus.UNPAID,
            created_at__lt=cutoff,
            # Mijoz "To'ladim" bosgan — pulni menejer tekshiradi, avtomatik bekor qilinmaydi
            payment_claimed_at__isnull=True,
        ).order_by("pk")
        done = 0
        for order in orders:
            if dry_run:
                self.stdout.write(f"#{order.pk} {order.created_at:%d.%m %H:%M} {order.total} so'm")
                continue
            if order.set_status(Order.Status.CANCELLED, note=f"To'lov {minutes} daqiqa ichida qilinmadi"):
                done += 1
        if dry_run:
            self.stdout.write(f"Jami: {orders.count()} ta (dry-run, hech narsa o'zgarmadi)")
        else:
            self.stdout.write(self.style.SUCCESS(f"Bekor qilindi: {done} ta buyurtma"))

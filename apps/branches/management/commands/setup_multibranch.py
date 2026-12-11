"""
Bitta filialli o'rnatmadan ko'p filialliga o'tish (qayta ishga tushirish xavfsiz):
  - filial yo'q bo'lsa — Sayt sozlamalaridagi oshxona manzili/koordinatasi bilan "Markaziy filial" yaratiladi;
  - filialsiz eski buyurtmalar va xodimlar (Super Admin'dan tashqari) shu filialga biriktiriladi.

    python manage.py setup_multibranch
"""
from django.core.management.base import BaseCommand

from apps.accounts.models import User
from apps.branches.models import Branch
from apps.core.models import SiteSettings
from apps.orders.models import Order


class Command(BaseCommand):
    help = "Ko'p filialli tizimga o'tish: markaziy filial, eski buyurtma va xodimlarni biriktirish."

    def handle(self, *args, **opts):
        branch = Branch.objects.order_by("pk").first()
        if branch is None:
            site = SiteSettings.load()
            branch = Branch.objects.create(
                name="Markaziy filial",
                address=site.address or "Toshkent",
                phone=site.phone,
                latitude=site.restaurant_lat,
                longitude=site.restaurant_lng,
                opening_time=site.opening_time,
                closing_time=site.closing_time,
            )
            self.stdout.write(f"  Filial yaratildi: {branch.name} ({branch.latitude}, {branch.longitude})")
        orders = Order.objects.filter(branch__isnull=True).update(branch=branch)
        staff = (
            User.objects.filter(branch__isnull=True)
            .exclude(role__in=(User.Role.CUSTOMER, User.Role.SUPER_ADMIN))
            .update(branch=branch)
        )
        self.stdout.write(self.style.SUCCESS(
            f"Tayyor: {orders} ta buyurtma va {staff} ta xodim “{branch.name}” filialiga biriktirildi."
        ))

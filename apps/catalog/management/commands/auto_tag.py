"""
Taomlarga ta'm teglarini avtomatik biriktirish.

    python manage.py auto_tag            # faqat tegsiz taomlar
    python manage.py auto_tag --all      # hammasiga qayta (qo'lda qo'yilganlar ustiga qo'shiladi)
"""
from django.core.management.base import BaseCommand

from apps.catalog.models import Product, RecipeItem, Tag
from apps.catalog.tagging import auto_tag


class Command(BaseCommand):
    help = "Taomlarga ta'm teglarini (go'shtli, achchiq, pishloqli...) avtomatik biriktiradi."

    def add_arguments(self, parser):
        parser.add_argument("--all", action="store_true", help="Teg qo'yilgan taomlarni ham qayta ko'rib chiqish")

    def handle(self, *args, **opts):
        done = auto_tag(Product, Tag, RecipeItem, only_untagged=not opts["all"])
        names = dict(Product.objects.values_list("pk", "name"))
        for pk, slugs in done.items():
            self.stdout.write(f"  {names.get(pk)}: {', '.join(slugs) or '—'}")
        self.stdout.write(self.style.SUCCESS(f"Tayyor: {len(done)} ta taom ko'rib chiqildi."))

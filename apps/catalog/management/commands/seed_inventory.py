"""
Ombor uchun boshlang'ich ma'lumot: asosiy masalliqlar (xamir, sous, pishloq...), qoldiqlar va pitsalar retsepti,
hamda test uchun Oshpaz hisobi (cook). Taomlarning o'ziga (nomi, narxi, rasmi) tegilmaydi.

    python manage.py seed_inventory

Qayta ishga tushirish xavfsiz: mavjud qoldiq, retsept va parollar o'zgarmaydi — faqat yetishmayotgani qo'shiladi.
"""
from decimal import Decimal

from django.core.management.base import BaseCommand
from django.db import transaction

from apps.catalog.inventory import refresh_availability
from apps.branches.models import Branch
from apps.catalog.models import Ingredient, IngredientStock, Product, RecipeItem

D = Decimal
# nom (uz, ru, en), birlik, boshlang'ich qoldiq, "kam qoldi" chegarasi, qo'shimcha porsiya
BASE = {
    "dough": (("Xamir", "Тесто", "Dough"), "g", 30000, 3000, 0),
    "sauce": (("Pomidor sousi", "Томатный соус", "Tomato sauce"), "ml", 15000, 1500, 0),
    "mozzarella": (("Motsarella", "Моцарелла", "Mozzarella"), "g", 20000, 2000, 40),
    "pepperoni": (("Pepperoni", "Пепперони", "Pepperoni"), "g", 8000, 800, 40),
    "meat": (("Mol go'shti", "Говядина", "Beef"), "g", 8000, 800, 0),
    "mushroom": (("Qo'ziqorin", "Грибы", "Mushrooms"), "g", 6000, 600, 40),
    "tomato": (("Pomidor", "Помидоры", "Tomatoes"), "g", 6000, 600, 0),
    "seafood": (("Dengiz mahsulotlari", "Морепродукты", "Seafood"), "g", 5000, 500, 0),
    "jalapeno": (("Xalapenyo", "Халапеньо", "Jalapeños"), "g", 2000, 200, 20),
    "olives": (("Zaytun", "Оливки", "Olives"), "g", 3000, 300, 25),
    "bacon": (("Bekon", "Бекон", "Bacon"), "g", 4000, 400, 40),
}
# 28 sm uchun miqdor; 22 sm — ×0.7, 33 sm — ×1.4
COMMON = {"dough": 250, "sauce": 80, "mozzarella": 120}
BY_NAME = [
    # nomida shu so'z bo'lsa → qo'shimcha masalliqlar
    (("italyan",), {"pepperoni": 90, "tomato": 40}),
    (("go'sht", "gosht", "meat"), {"meat": 120, "pepperoni": 40}),
    (("argentina",), {"meat": 100, "jalapeno": 15}),
    (("pishloq", "cheese"), {"mozzarella": 80}),
    (("pomidor", "tomato"), {"tomato": 120}),
    (("venetsiya", "sea"), {"seafood": 120, "olives": 20}),
    (("qo'ziqorin", "mushroom"), {"mushroom": 120}),
]
SCALE = {22: D("0.7"), 28: D("1"), 33: D("1.4")}


class Command(BaseCommand):
    help = "Ombor: asosiy masalliqlar, qoldiq va pitsa retseptlari + test uchun Oshpaz hisobi."

    @transaction.atomic
    def handle(self, *args, **opts):
        ings = {}
        for key, ((uz, ru, en), unit, stock, low, portion) in BASE.items():
            ing = Ingredient.objects.filter(name_uz__iexact=uz).first() or Ingredient.objects.filter(name__iexact=uz).first()
            if ing is None:
                ing = Ingredient(name=uz, name_uz=uz, name_ru=ru, name_en=en, price=0)
            if ing.pk is None:
                ing.unit = unit
            if not ing.extra_portion and portion:
                ing.extra_portion = D(portion)
            ing.save()
            # Har filial omboriga boshlang'ich qoldiq (mavjudiga tegilmaydi)
            for branch in Branch.objects.all():
                IngredientStock.objects.get_or_create(
                    branch=branch, ingredient=ing, defaults={"stock": D(stock), "low_stock_threshold": D(low)})
            ings[key] = ing

        recipes = 0
        for product in Product.objects.prefetch_related("sizes", "recipe"):
            sizes = [s for s in product.sizes.all() if s.size_cm]
            if not sizes or product.recipe.exists():
                continue  # pitsa emas yoki retsepti allaqachon bor
            parts = dict(COMMON)
            name = product.name_uz.lower() if getattr(product, "name_uz", None) else product.name.lower()
            for words, extra in BY_NAME:
                if any(w in name for w in words):
                    for k, v in extra.items():
                        parts[k] = parts.get(k, 0) + v
            for size in sizes:
                factor = SCALE.get(size.size_cm, D("1"))
                for key, qty in parts.items():
                    RecipeItem.objects.create(product=product, size=size, ingredient=ings[key], quantity=(D(qty) * factor).quantize(D("1")))
                    recipes += 1

        back = [p for branch in Branch.objects.all() for p in refresh_availability(branch.pk)]

        self.stdout.write(self.style.SUCCESS(
            f"Masalliqlar: {len(ings)}, yangi retsept qatorlari: {recipes}."
            + (f" Menyuga qaytdi: {', '.join(p.name for p in back)}" if back else "")
        ))

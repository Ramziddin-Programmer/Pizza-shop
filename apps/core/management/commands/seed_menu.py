"""
Dizayndagi menyu, Events va sozlamalar bilan bazani to'ldiradi.

    python manage.py seed_menu           # mavjud bo'lmaganlarini qo'shadi
Mavjud taomlarga tegmaydi: faqat yo'qlarini qo'shadi (haqiqiy menyu va buyurtmalar xavfsiz).
"""
from decimal import Decimal
from pathlib import Path

from django.core.files import File
from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.db import transaction
from django.db.models import Q

from apps.catalog.models import Category, Ingredient, Product, ProductSize
from apps.core.models import Event, SiteSettings
from apps.orders.models import DeliveryTariff

SEED = Path(__file__).resolve().parents[2] / "seed"
# Veb uchun siqilgan (faststart) video — tools/build_demo_assets.py yaratadi
SEED_VIDEO = SEED / "video" / "cooking-process.mp4"

# Matnlar 3 tilda: {"uz": ..., "ru": ..., "en": ...} → name_uz, name_ru, name_en (django-modeltranslation)
CATEGORIES = [
    ("meat", {"uz": "Go'shtli", "ru": "Мясные", "en": "Meat"}, "🥩"),
    ("vegetarian", {"uz": "Vegetarian", "ru": "Вегетарианские", "en": "Vegetarian"}, "🥦"),
    ("sea-products", {"uz": "Dengiz mahsulotlari", "ru": "Морепродукты", "en": "Sea products"}, "🦐"),
    ("mushroom", {"uz": "Qo'ziqorinli", "ru": "Грибные", "en": "Mushroom"}, "🍄"),
]

INGREDIENTS = [
    ({"uz": "Motsarella", "ru": "Моцарелла", "en": "Mozzarella"}, 8000),
    ({"uz": "Pepperoni", "ru": "Пепперони", "en": "Pepperoni"}, 10000),
    ({"uz": "Qo'ziqorin", "ru": "Грибы", "en": "Mushrooms"}, 6000),
    ({"uz": "Xalapenyo", "ru": "Халапеньо", "en": "Jalapeño"}, 5000),
    ({"uz": "Zaytun", "ru": "Оливки", "en": "Olives"}, 5000),
    ({"uz": "Bekon", "ru": "Бекон", "en": "Bacon"}, 12000),
]

FILLING = {
    "uz": "Tarkibi: piyoz, kartoshka, pomidor, qo'ziqorin, pishloq, zaytun, go'sht",
    "ru": "Начинка: лук, картофель, помидоры, грибы, сыр, оливки, мясо",
    "en": "Filling: onion, potato, tomato, mushrooms, cheese, olives, meat",
}

# slug, nomi, asosiy kategoriya, qo'shimcha kategoriyalar, popular, narxlar (22/28/33), tarkibi
PRODUCTS = [
    ("italian", {"uz": "Italyan", "ru": "Итальянская", "en": "Italian"}, "meat", [], False, (59000, 79000, 95000), FILLING),
    ("venecia", {"uz": "Venetsiya", "ru": "Венеция", "en": "Venecia"}, "sea-products", ["mushroom"], False, (55000, 74000, 89000), {
        "uz": "Tarkibi: krevetka, midiya, qo'ziqorin, pomidor, pishloq, zaytun",
        "ru": "Начинка: креветки, мидии, грибы, помидоры, сыр, оливки",
        "en": "Filling: shrimp, mussels, mushrooms, tomato, cheese, olives",
    }),
    ("meat", {"uz": "Go'shtli", "ru": "Мясная", "en": "Meat"}, "meat", [], False, (65000, 89000, 105000), FILLING),
    ("cheese", {"uz": "Pishloqli", "ru": "Сырная", "en": "Cheese"}, "vegetarian", [], False, (52000, 79000, 92000), {
        "uz": "Tarkibi: motsarella, parmezan, chedder, dor blyu, pomidor sousi",
        "ru": "Начинка: моцарелла, пармезан, чеддер, дор блю, томатный соус",
        "en": "Filling: mozzarella, parmesan, cheddar, dor blue, tomato sauce",
    }),
    ("argentina", {"uz": "Argentina", "ru": "Аргентина", "en": "Argentina"}, "meat", [], True, (55000, 74000, 89000), FILLING),
    ("gribnaya", {"uz": "Qo'ziqorinli", "ru": "Грибная", "en": "Mushroom"}, "mushroom", ["vegetarian"], True, (49000, 64000, 79000), {
        "uz": "Tarkibi: shampinyon, piyoz, pishloq, qaymoqli sous, ko'katlar",
        "ru": "Начинка: шампиньоны, лук, сыр, сливочный соус, зелень",
        "en": "Filling: champignons, onion, cheese, cream sauce, herbs",
    }),
    ("tomato", {"uz": "Pomidorli", "ru": "Томатная", "en": "Tomato"}, "vegetarian", [], True, (49000, 69000, 84000), {
        "uz": "Tarkibi: pomidor, rayhon, motsarella, zaytun, sarimsoqli sous",
        "ru": "Начинка: помидоры, базилик, моцарелла, оливки, чесночный соус",
        "en": "Filling: tomato, basil, mozzarella, olives, garlic sauce",
    }),
    ("italian-x2", {"uz": "Italyan x2", "ru": "Итальянская x2", "en": "Italian x2"}, "meat", ["mushroom"], True, (62000, 82000, 99000), FILLING),
]

EVENTS = [
    ("how-we-cooking",
     {"uz": "Qanday pishiramiz", "ru": "Как мы готовим", "en": "How we cook"},
     {"uz": "Oshpazlarimiz xamirni qanday qorishini va har bir pitsani tosh pechda pishirishini tomosha qiling.",
      "ru": "Посмотрите, как наши повара замешивают тесто и выпекают каждую пиццу в каменной печи.",
      "en": "Watch our chefs knead the dough and bake every pizza in a stone oven."}),
    ("our-blog",
     {"uz": "Bizning blog", "ru": "Наш блог", "en": "Our blog"},
     {"uz": "Pitseriyamizdan retseptlar, yangiliklar va parda ortidagi hikoyalar.",
      "ru": "Рецепты, новости и закулисные истории нашей пиццерии.",
      "en": "Recipes, news and backstage stories from our pizzeria."}),
    ("two-pizza",
     {"uz": "Ikki pitsa bir narxda", "ru": "Две пиццы по цене одной", "en": "Two pizzas for the price of one"},
     {"uz": "Har seshanba ikkita pitsa buyurtma qiling va bittasi uchun to'lang.",
      "ru": "Каждый вторник закажите две пиццы и заплатите за одну.",
      "en": "Every Tuesday, order two pizzas and pay for one."}),
    ("kitchen-tour",
     {"uz": "Oshxonaga sayohat", "ru": "Экскурсия на кухню", "en": "Kitchen tour"},
     {"uz": "Oshxonamizga keling va oshpazimiz bilan birga o'z pitsangizni tayyorlang.",
      "ru": "Приходите на нашу кухню и приготовьте свою пиццу вместе с шеф-поваром.",
      "en": "Visit our kitchen and make your own pizza with our chef."}),
    ("free-coffee",
     {"uz": "3 ta pitsaga bepul qahva", "ru": "Кофе в подарок за 3 пиццы", "en": "Free coffee with 3 pizzas"},
     {"uz": "Uchta pitsa buyurtma qiling va sovg'a sifatida qahva oling.",
      "ru": "Закажите три пиццы и получите кофе в подарок.",
      "en": "Order three pizzas and get a coffee as a gift."}),
    ("instagram",
     {"uz": "Bizning Instagram", "ru": "Наш Instagram", "en": "Our Instagram"},
     {"uz": "Har kungi promokodlar va sovrinli o'yinlar uchun bizni kuzatib boring.",
      "ru": "Подписывайтесь: каждый день промокоды и розыгрыши.",
      "en": "Follow us for daily promo codes and giveaways."}),
    ("why-us",
     {"uz": "Nega aynan biz?", "ru": "Почему мы?", "en": "Why choose us?"},
     {"uz": "Yangi masalliqlar, 30 daqiqada yetkazish va kuryer kechiksa bepul pitsa.",
      "ru": "Свежие продукты, доставка за 30 минут и бесплатная пицца, если курьер опоздал.",
      "en": "Fresh ingredients, 30-minute delivery and free pizza if the courier is late."}),
]

def tr(field, values):
    """tr("name", {"uz": "A", "ru": "Б"}) → {"name_uz": "A", "name_ru": "Б"}"""
    return {f"{field}_{lang}": text for lang, text in values.items()}


class Command(BaseCommand):
    help = "Boshlang'ich menyu, Events va sozlamalarni yaratadi (yangi o'rnatish uchun)"

    @transaction.atomic
    def handle(self, *args, **opts):
        # Tarjima ustunlari endi qo'shilgan bo'lsa — eski qiymatlarni asosiy tilga (uz) ko'chiradi
        call_command("update_translation_fields", verbosity=0)

        cats = {}
        for order, (slug, names, emoji) in enumerate(CATEGORIES):
            cat, _ = Category.objects.get_or_create(slug=slug, defaults={"emoji": emoji, "sort_order": order})
            Category.objects.filter(pk=cat.pk).update(**tr("name", names), name=names["uz"])
            cats[slug] = cat

        ingredients = []
        for order, (names, price) in enumerate(INGREDIENTS):
            ing = Ingredient.objects.filter(
                Q(name_en=names["en"]) | Q(name_uz=names["en"]) | Q(name_uz=names["uz"])
            ).first()
            if ing is None:
                ing = Ingredient.objects.create(price=price, sort_order=order, **tr("name", names))
            Ingredient.objects.filter(pk=ing.pk).update(**tr("name", names), name=names["uz"])
            ingredients.append(ing)

        for order, (slug, names, cat, extra, popular, prices, filling) in enumerate(PRODUCTS):
            texts = {**tr("name", names), **tr("description", filling), "name": names["uz"], "description": filling["uz"]}
            if Product.objects.filter(slug=slug).exists():
                Product.objects.filter(slug=slug).update(**texts)
                continue
            p = Product(slug=slug, category=cats[cat], is_popular=popular, sort_order=order, **texts)
            with open(SEED / "products" / f"{slug}.webp", "rb") as f:
                p.image.save(f"{slug}.webp", File(f), save=False)
            p.save()
            p.extra_categories.set([cats[c] for c in extra])
            p.allowed_ingredients.set(ingredients)
            for size, price in zip((22, 28, 33), prices):
                ProductSize.objects.create(product=p, size_cm=size, price=Decimal(price), is_default=(size == 28))

        for order, (slug, titles, texts) in enumerate(EVENTS):
            fields = {
                **tr("title", titles), **tr("short_text", texts), **tr("description", texts),
                "title": titles["uz"], "short_text": texts["uz"], "description": texts["uz"],
            }
            if Event.objects.filter(slug=slug).exists():
                Event.objects.filter(slug=slug).update(**fields)
                continue
            e = Event(slug=slug, sort_order=order, **fields)
            with open(SEED / "events" / f"{slug}.webp", "rb") as f:
                e.image.save(f"{slug}.webp", File(f), save=False)
            e.save()

        if not DeliveryTariff.objects.exists():
            for km, price, minutes in [(3, 10000, 30), (7, 15000, 40), (15, 25000, 60)]:
                DeliveryTariff.objects.create(max_distance_km=km, price=price, estimated_minutes=minutes)

        site = SiteSettings.load()
        if not site.cooking_video and SEED_VIDEO.exists():
            with open(SEED_VIDEO, "rb") as f:
                site.cooking_video.save("cooking-process.mp4", File(f), save=False)
            site.save()

        self.stdout.write(self.style.SUCCESS(
            f"Tayyor: {Category.objects.count()} kategoriya, {Product.objects.count()} taom, "
            f"{Event.objects.count()} event."
        ))

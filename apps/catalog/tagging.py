"""
Taomlarga ta'm teglarini avtomatik biriktirish (migratsiya va `python manage.py auto_tag` ishlatadi).

Tavsiflar ko'pincha bir-biriga o'xshash (deyarli hammasida pishloq, pomidor bor), shuning uchun teg
asosan o'ziga xos belgilardan olinadi: taom nomi, kategoriyasi va retseptdagi xarakterli masalliqlar.
Tavsifdan faqat kam uchraydigan belgilar (achchiq, tovuq, ko'p turdagi pishloq) olinadi.

Modul modellarni import qilmaydi — migratsiyadagi tarixiy modellar ham uzatilishi mumkin.
"""
import re

# slug: (uz, ru, en, emoji, tartib)
TAGS = {
    "meat": ("Go'shtli", "Мясная", "Meaty", "🥩", 1),
    "spicy": ("Achchiq", "Острая", "Spicy", "🌶", 2),
    "cheese": ("Pishloqli", "Сырная", "Cheesy", "🧀", 3),
    "chicken": ("Tovuqli", "С курицей", "Chicken", "🍗", 4),
    "veggie": ("Sabzavotli", "Овощная", "Veggie", "🥦", 5),
    "mushroom": ("Qo'ziqorinli", "Грибная", "Mushroom", "🍄", 6),
    "seafood": ("Dengiz mahsulotli", "С морепродуктами", "Seafood", "🦐", 7),
}

CATEGORY_TAGS = {"meat": "meat", "vegetarian": "veggie", "sea-products": "seafood", "seafood": "seafood", "mushroom": "mushroom", "chicken": "chicken"}

# Nomda shu so'z bo'lsa — teg (barcha teglar)
NAME_WORDS = {
    "meat": ["go'sht", "gosht", "meat", "мяс", "pepperoni", "пеппер", "bekon", "bacon", "kolbas", "salami", "barbekyu", "bbq"],
    "spicy": ["achchiq", "spicy", "остр", "diablo", "диабло", "chili", "чили", "xalapenyo", "jalapeno", "meksika", "mexic"],
    "cheese": ["pishloq", "cheese", "сыр", "4 ", "quattro", "formaggi"],
    "chicken": ["tovuq", "chicken", "кури", "цыпл"],
    "veggie": ["pomidor", "tomato", "томат", "помидор", "sabzavot", "vegetar", "вегет", "овощ", "margarita", "маргарит"],
    "mushroom": ["qo'ziqorin", "goziqorin", "mushroom", "гриб", "shampinyon"],
    "seafood": ["dengiz", "sea", "мор", "krevetka", "shrimp", "кревет", "venetsiya", "tuna", "тунец"],
}
# Tavsifdan faqat kam uchraydiganlari
DESCRIPTION_WORDS = {
    "spicy": ["achchiq", "spicy", "остр", "xalapenyo", "jalapeno", "халапень", "chili", "чили", "qalampir"],
    "chicken": ["tovuq", "chicken", "кури"],
    "seafood": ["krevetka", "shrimp", "midiya", "mussel", "кревет", "мидии", "kalmar"],
}
CHEESE_WORDS = ["motsarella", "mozzarella", "parmezan", "parmesan", "chedder", "cheddar", "dor blyu", "dor blue", "gorgonzola", "fetta", "feta"]
# Retseptdagi xarakterli masalliq (xamir, sous, oddiy motsarella hisobga olinmaydi)
INGREDIENT_WORDS = {
    "meat": ["go'sht", "pepperoni", "bekon", "bacon", "beef", "kolbas", "salami"],
    "spicy": ["xalapenyo", "jalapeno", "chili", "qalampir"],
    "chicken": ["tovuq", "chicken"],
    "veggie": ["pomidor", "tomato", "zaytun", "olive", "bolgar"],
    "mushroom": ["qo'ziqorin", "mushroom", "shampinyon"],
    "seafood": ["dengiz", "seafood", "krevetka", "shrimp"],
}
IGNORED_INGREDIENTS = ["xamir", "dough", "sous", "sauce", "motsarella", "mozzarella"]


def _has(text: str, words) -> bool:
    return any(w in text for w in words)


def tags_for(names: list[str], descriptions: list[str], category_slugs: list[str], ingredient_names: list[str]) -> set[str]:
    name = " ".join(n for n in names if n).lower() + " "
    desc = " ".join(d for d in descriptions if d).lower()
    result = {CATEGORY_TAGS[c] for c in category_slugs if c in CATEGORY_TAGS}
    result |= {slug for slug, words in NAME_WORDS.items() if _has(name, words)}
    result |= {slug for slug, words in DESCRIPTION_WORDS.items() if _has(desc, words)}
    if sum(1 for w in CHEESE_WORDS if re.search(re.escape(w), desc)) >= 3:
        result.add("cheese")  # 3+ turdagi pishloq — "pishloqli"
    for ing in (i.lower() for i in ingredient_names if i):
        if _has(ing, IGNORED_INGREDIENTS):
            continue
        result |= {slug for slug, words in INGREDIENT_WORDS.items() if _has(ing, words)}
    return result


def ensure_tags(Tag) -> dict:
    tags = {}
    for slug, (uz, ru, en, emoji, order) in TAGS.items():
        tag, _ = Tag.objects.get_or_create(
            slug=slug, defaults={"name": uz, "name_uz": uz, "name_ru": ru, "name_en": en, "emoji": emoji, "sort_order": order}
        )
        tags[slug] = tag
    return tags


def auto_tag(Product, Tag, RecipeItem=None, *, only_untagged: bool = True) -> dict:
    """{product_id: [slug, ...]} — biriktirilgan teglar. only_untagged=True: qo'lda teg qo'yilganlarga tegilmaydi."""
    tags = ensure_tags(Tag)
    done = {}
    for p in Product.objects.select_related("category").prefetch_related("extra_categories", "tags"):
        if only_untagged and p.tags.exists():
            continue
        ingredients = []
        if RecipeItem is not None:
            ingredients = [
                n for row in RecipeItem.objects.filter(product=p).select_related("ingredient").distinct()
                for n in (row.ingredient.name_uz, row.ingredient.name_en)
            ]
        slugs = tags_for(
            [getattr(p, f, "") for f in ("name_uz", "name_ru", "name_en")] or [p.name],
            [getattr(p, f, "") for f in ("description_uz", "description_ru", "description_en")],
            [p.category.slug] + [c.slug for c in p.extra_categories.all()],
            ingredients,
        )
        if slugs:
            p.tags.add(*[tags[s] for s in slugs])
        done[p.pk] = sorted(slugs)
    return done

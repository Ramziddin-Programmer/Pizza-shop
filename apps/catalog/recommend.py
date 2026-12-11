"""
Aqlli tavsiya tizimi (AI Recommendation Engine) — tashqi API'siz, Django'ning o'zida.

Algoritm (kontentga asoslangan filtrlash + yangilik):
  1. Mijozning "ta'm profili": oldingi buyurtmalaridagi taomlar soni (yangi buyurtma og'irroq —
     yarim yemirilish 60 kun), sevimlilar (♥) va sharhlari (4–5★ — plyus, 1–2★ — minus).
  2. Profil teglarga o'tkaziladi: har bir taomning teglari (go'shtli, achchiq...) uning og'irligini oladi.
  3. Har bir hozir buyurtma qilsa bo'ladigan pitsa baholanadi:
        o'xshashlik (kosinus: mijoz teglari ↔ pitsa teglari)
        × yangilik (mijoz uni qancha kam olgan bo'lsa — shuncha yuqori)
        + ozgina ommaboplik (teng bo'lganda bozor xiti ustun)
     Mijozning eng sevimli pitsasi tavsiya qilinmaydi — u uni baribir biladi.
  4. Tarix bo'sh (yangi mijoz yoki mehmon) — oxirgi 30 kunda eng ko'p sotilgan "Bozor xiti".
"""
import math
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import timedelta

from django.db.models import Prefetch, Sum
from django.utils import timezone
from django.utils.translation import gettext as _

from .models import Favorite, Product, ProductReview, ProductSize, Tag

HALF_LIFE_DAYS = 60
FAVORITE_WEIGHT = 1.5
POPULARITY_WEIGHT = 0.08
BESTSELLER_DAYS = 30


@dataclass
class Recommendation:
    product: Product
    kind: str  # "personal" | "popular"
    text: str
    tags: list = field(default_factory=list)  # mos kelgan teglar
    favorite: Product | None = None
    score: float = 0.0

    def to_public(self) -> dict:
        from apps.orders.customer import cart_item

        size = self.product.default_size
        return {
            "kind": self.kind,
            "text": self.text,
            "productId": self.product.pk,
            "name": self.product.name,
            "description": self.product.description,
            "image": self.product.image.url if self.product.image else "",
            "price": float(size.price) if size else 0,
            "sizeLabel": (f"{size.size_cm} {_('cm')}" if size.size_cm else size.display_name) if size else "",
            "tags": [{"slug": t.slug, "name": t.name, "emoji": t.emoji} for t in self.tags],
            "favorite": self.favorite.name if self.favorite else None,
            "score": round(self.score, 3),
            "cartItem": cart_item(self.product, size) if size else None,
        }


def _candidates():
    """Hozir buyurtma qilsa bo'ladigan pitsalar (o'lchamli taomlar); bo'lmasa — istalgan taom."""
    qs = (
        Product.objects.orderable()
        .prefetch_related("tags", Prefetch("sizes", queryset=ProductSize.objects.order_by("size_cm", "price")))
        .order_by("sort_order", "name")
    )
    products = list(qs)
    pizzas = [p for p in products if any(s.size_cm for s in p.sizes.all())]
    return pizzas or products


def _sales(product_ids, days=BESTSELLER_DAYS) -> dict:
    from apps.orders.models import Order, OrderItem

    since = timezone.now() - timedelta(days=days)
    rows = (
        OrderItem.objects.filter(product_id__in=product_ids, is_gift=False, order__created_at__gte=since)
        .exclude(order__status=Order.Status.CANCELLED)
        .values("product_id").annotate(n=Sum("quantity"))
    )
    return {r["product_id"]: r["n"] for r in rows}


def taste_profile(user, now=None) -> tuple[dict, dict]:
    """(og'irliklar {product_id: float}, necha marta olgan {product_id: int})."""
    from apps.orders.models import Order, OrderItem

    now = now or timezone.now()
    weights, bought = defaultdict(float), defaultdict(int)
    items = (
        OrderItem.objects.filter(order__user=user, is_gift=False, product__isnull=False)
        .exclude(order__status__in=(Order.Status.CANCELLED, Order.Status.PENDING_PAYMENT))
        .values_list("product_id", "quantity", "order__created_at")
    )
    for pid, qty, created in items:
        age = max((now - created).days, 0)
        weights[pid] += qty * 0.5 ** (age / HALF_LIFE_DAYS)
        bought[pid] += qty
    for pid in Favorite.objects.filter(user=user).values_list("product_id", flat=True):
        weights[pid] += FAVORITE_WEIGHT
    for pid, rating in ProductReview.objects.filter(user=user).values_list("product_id", "rating"):
        weights[pid] += {5: 1.0, 4: 0.5, 2: -1.5, 1: -3.0}.get(rating, 0)
    return dict(weights), dict(bought)


def _tag_vector(weights: dict) -> dict:
    vec = defaultdict(float)
    products = Product.objects.filter(pk__in=[p for p, w in weights.items() if w > 0]).prefetch_related("tags")
    for p in products:
        for t in p.tags.all():
            vec[t.pk] += weights[p.pk]
    return dict(vec)


def _popular(candidates, sales, exclude=()) -> Product | None:
    pool = [p for p in candidates if p.pk not in exclude] or candidates
    if not pool:
        return None
    return max(pool, key=lambda p: (sales.get(p.pk, 0), p.is_popular, -p.sort_order))


def _tags_phrase(tags) -> str:
    return ", ".join(f"{t.emoji} {t.name}".strip() for t in tags)


def recommend(user=None, *, now=None) -> Recommendation | None:
    candidates = _candidates()
    if not candidates:
        return None
    sales = _sales([p.pk for p in candidates])

    weights, bought = taste_profile(user, now) if user is not None and user.is_authenticated else ({}, {})
    if not any(w > 0 for w in weights.values()):
        pick = _popular(candidates, sales)
        return Recommendation(
            product=pick, kind="popular",
            text=_("Market hit 🔥 “%(pick)s” is our customers' favourite this month. Try it — you will love it!") % {"pick": pick.name},
            tags=list(pick.tags.all())[:3],
        )

    vec = _tag_vector(weights)
    norm = math.sqrt(sum(v * v for v in vec.values())) or 1.0
    favorite_id = max(weights, key=weights.get)
    top_sales = max(sales.values(), default=0) or 1

    def score(p):
        tags = [t.pk for t in p.tags.all()]
        similarity = sum(vec.get(t, 0) for t in tags) / (norm * math.sqrt(len(tags))) if tags else 0.0
        novelty = 1 / (1 + bought.get(p.pk, 0))
        return similarity * novelty + POPULARITY_WEIGHT * sales.get(p.pk, 0) / top_sales

    pool = [p for p in candidates if p.pk != favorite_id and weights.get(p.pk, 0) >= 0] or candidates
    scored = sorted(((score(p), p) for p in pool), key=lambda x: (x[0], -x[1].sort_order), reverse=True)
    best_score, pick = scored[0]
    if best_score <= POPULARITY_WEIGHT:  # teglar umuman mos kelmadi — mijoz olmagan bozor xiti
        pick = _popular(candidates, sales, exclude=set(bought) | {favorite_id})

    favorite = Product.objects.filter(pk=favorite_id).prefetch_related("tags").first()
    liked = sorted(vec, key=vec.get, reverse=True)
    tag_map = {t.pk: t for t in Tag.objects.filter(pk__in=liked)}
    pick_tags = {t.pk for t in pick.tags.all()}
    shared = [tag_map[t] for t in liked if t in pick_tags][:2] or [tag_map[t] for t in liked[:2] if t in tag_map]

    if favorite and shared:
        text = _("You love “%(fav)s” and %(tags)s flavours — according to our analysis, our “%(pick)s” pizza will definitely suit you too!") % {
            "fav": favorite.name, "tags": _tags_phrase(shared), "pick": pick.name}
    elif favorite:
        text = _("You often order “%(fav)s” — we think “%(pick)s” will be your next favourite!") % {"fav": favorite.name, "pick": pick.name}
    else:
        text = _("Based on your taste, we picked “%(pick)s” for you!") % {"pick": pick.name}
    return Recommendation(product=pick, kind="personal", text=text, tags=shared, favorite=favorite, score=best_score)

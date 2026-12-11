"""
Taomning alohida sahifasi: /menu/<slug>/ (ruscha /ru/menu/<slug>/, inglizcha /en/menu/<slug>/).

SEO uchun: o'z sarlavhasi va tavsifi, Open Graph rasmi (Telegram / Instagram'da ulashganda kartochka),
schema.org Product + BreadcrumbList (JSON-LD), kanonik havola. Kartochkadagi kabi o'lcham, masalliq va
"Savatchaga" ishlaydi (static/js/app.js → pizzaCard).
"""
from django.db.models import Prefetch
from django.http import Http404
from django.shortcuts import redirect
from django.urls import reverse
from django.views.generic import TemplateView

from .models import Favorite, Ingredient, Product, ProductReview, ProductSize


def published_products():
    return (
        Product.objects.published()
        .select_related("category")
        .prefetch_related(
            Prefetch("sizes", queryset=ProductSize.objects.order_by("size_cm", "price")),
            Prefetch("allowed_ingredients", queryset=Ingredient.objects.filter(is_available=True)),
            "extra_categories",
            Prefetch("combo_items", queryset=_combo_items_qs()),
            Prefetch(
                "reviews",
                queryset=ProductReview.objects.filter(is_approved=True).prefetch_related("user").order_by("-created_at"),
                to_attr="approved_reviews",
            ),
        )
    )


def _combo_items_qs():
    from .models import ComboItem

    return ComboItem.objects.select_related("item", "size").order_by("sort_order", "pk")


def product_jsonld(request, p, data: dict) -> list:
    """schema.org: Product (narx oralig'i, mavjudligi, reyting) va BreadcrumbList."""
    url = request.build_absolute_uri(reverse("catalog:product", args=[p.slug]))
    prices = [s["price"] for s in data["sizes"]] or [0]
    product = {
        "@context": "https://schema.org",
        "@type": "Product",
        "name": p.name,
        "description": p.description or p.name,
        "url": url,
        "category": p.category.name,
        "offers": {
            "@type": "AggregateOffer",
            "priceCurrency": "UZS",
            "lowPrice": f"{min(prices):.0f}",
            "highPrice": f"{max(prices):.0f}",
            "offerCount": len(prices),
            "availability": "https://schema.org/InStock" if p.is_available else "https://schema.org/OutOfStock",
        },
    }
    if p.image:
        product["image"] = request.build_absolute_uri(p.image.url)
    if data["reviewsCount"]:
        product["aggregateRating"] = {"@type": "AggregateRating", "ratingValue": data["rating"], "reviewCount": data["reviewsCount"]}
    home = request.build_absolute_uri(reverse("core:home"))
    breadcrumbs = {
        "@context": "https://schema.org",
        "@type": "BreadcrumbList",
        "itemListElement": [
            {"@type": "ListItem", "position": 1, "name": "Menu", "item": home + "#menu"},
            {"@type": "ListItem", "position": 2, "name": p.category.name, "item": home + "#menu"},
            {"@type": "ListItem", "position": 3, "name": p.name, "item": url},
        ],
    }
    return [product, breadcrumbs]


class ProductDetailView(TemplateView):
    template_name = "catalog/product_detail.html"

    def get(self, request, *args, **kwargs):
        if request.user.is_authenticated and request.user.is_employee:
            from apps.accounts.roles import panel_url

            return redirect(panel_url(request.user) or "accounts:staff_login")
        return super().get(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        from apps.core.views import product_to_dict

        ctx = super().get_context_data(**kwargs)
        products = list(published_products())
        product = next((p for p in products if p.slug == kwargs["slug"]), None)
        if product is None:
            raise Http404
        user = self.request.user
        favorites = set(Favorite.objects.filter(user=user).values_list("product_id", flat=True)) if user.is_authenticated else set()
        # O'xshash taomlar: shu kategoriyadan, keyin mashhurlari
        related = [p for p in products if p.pk != product.pk and p.category_id == product.category_id]
        related += [p for p in products if p.pk != product.pk and p.is_popular and p not in related]
        related = related[:4]
        data = product_to_dict(product, favorites)
        # Yarim-yarim tanlash oynasi uchun — boshqa pitsalar ham (kartochkasi chizilmaydi, faqat ma'lumot)
        halves = [p for p in products if p.pk != product.pk and p not in related and p.allow_half and p.is_pizza] if data["allowHalf"] else []
        ctx.update(
            product=product,
            product_data=data,
            related=related,
            products_data=[data] + [product_to_dict(p, favorites) for p in related + halves],
            jsonld=product_jsonld(self.request, product, data),
            reviews=data["reviews"],
            canonical_url=self.request.build_absolute_uri(reverse("catalog:product", args=[product.slug])),
        )
        return ctx

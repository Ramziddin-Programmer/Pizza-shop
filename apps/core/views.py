from django.templatetags.static import static
from django.urls import reverse
from django.views.generic import TemplateView

from apps.catalog.models import Category, Favorite, Product

from .models import Event


def product_to_dict(p: Product, favorites: set | None = None) -> dict:
    """Alpine.js kartochkasi uchun ma'lumot (narxni real vaqtda hisoblash, reyting, sharhlar, sevimli)."""
    reviews = list(getattr(p, "approved_reviews", []))
    sizes = list(p.sizes.all())
    default = next((s for s in sizes if s.is_default), sizes[1] if len(sizes) > 2 else (sizes[0] if sizes else None))
    return {
        "id": p.id,
        "name": p.name,
        "image": p.image.url if p.image else "",
        "available": p.is_available and all(ci.item.is_active and ci.item.is_available for ci in p.combo_items.all()),
        "categories": [p.category.slug] + [c.slug for c in p.extra_categories.all()],
        "sizes": [
            {"id": s.id, "label": s.size_cm or s.display_name, "price": float(s.price), "isPizza": bool(s.size_cm)}
            for s in sizes
        ],
        "defaultSizeId": default.id if default else None,
        "ingredients": [
            {"id": i.id, "name": i.name, "price": float(i.price)}
            for i in p.allowed_ingredients.all()
            if i.is_available
        ],
        "slug": p.slug,
        "url": reverse("catalog:product", args=[p.slug]),
        "description": p.description,
        "isPizza": p.is_pizza,
        # Yarim-yarim: faqat pitsalar (kombo emas)
        "allowHalf": p.allow_half and p.is_pizza and not p.is_combo,
        "combo": p.combo_lines(),
        "favorite": bool(favorites and p.id in favorites),
        "rating": round(sum(r.rating for r in reviews) / len(reviews), 1) if reviews else None,
        "reviewsCount": len(reviews),
        "reviews": [
            {
                "name": r.user.first_name or r.user.display_name,
                "rating": r.rating,
                "text": r.text,
                "photo": r.photo.url if r.photo else "",
                "date": r.created_at.strftime("%d.%m.%Y"),
            }
            for r in reviews[:5]
        ],
    }


class HomeView(TemplateView):
    template_name = "core/home.html"

    def get(self, request, *args, **kwargs):
        # Qat'iy rollar ajratish: Super Admin, Menejer, Kuryer va boshqa xodimlar mijozlar menyusini umuman ko'rmaydi —
        # darhol o'z paneliga. Pitsa buyurtma qilish uchun alohida Mijoz hisobidan kirish kerak.
        user = request.user
        if user.is_authenticated and user.is_employee:
            from django.shortcuts import redirect

            from apps.accounts.roles import panel_url

            return redirect(panel_url(user) or "accounts:staff_login")
        return super().get(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        from apps.catalog.pages import published_products

        products = list(published_products())
        user = self.request.user
        favorites = set(Favorite.objects.filter(user=user).values_list("product_id", flat=True)) if user.is_authenticated else set()
        ctx["categories"] = Category.objects.filter(is_active=True)
        ctx["products"] = products
        ctx["popular"] = [p for p in products if p.is_popular]
        ctx["products_data"] = [product_to_dict(p, favorites) for p in products]
        ctx["events"] = Event.objects.filter(is_active=True)[:7]
        # AI tavsiya (keyin mijoz kirsa — brauzer /api/recommendation/ dan yangisini oladi)
        from apps.catalog.recommend import recommend

        rec = recommend(user)
        ctx["ai_recommendation"] = rec.to_public() if rec else None
        ctx["jsonld"] = restaurant_jsonld(self.request, products)
        return ctx


def restaurant_jsonld(request, products) -> dict:
    """schema.org Restaurant: Google qidiruvida manzil, telefon, ish vaqti va menyu."""
    from apps.branches.models import Branch

    from .models import SiteSettings

    site = SiteSettings.load()
    home = request.build_absolute_uri(reverse("core:home"))
    data = {
        "@context": "https://schema.org",
        "@type": "Restaurant",
        "name": site.name,
        "url": home,
        "telephone": site.phone,
        "servesCuisine": ["Pizza", "Fast food"],
        "priceRange": "$$",
        "hasMenu": home + "#menu",
        "acceptsReservations": True,
        "image": request.build_absolute_uri(static("img/about-pizza.webp")),
        "openingHoursSpecification": {
            "@type": "OpeningHoursSpecification",
            "dayOfWeek": ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"],
            "opens": f"{site.opening_time:%H:%M}",
            "closes": f"{site.closing_time:%H:%M}",
        },
        "geo": {"@type": "GeoCoordinates", "latitude": float(site.restaurant_lat), "longitude": float(site.restaurant_lng)},
    }
    if site.address:
        data["address"] = {"@type": "PostalAddress", "streetAddress": site.address, "addressCountry": "UZ"}
    branches = list(Branch.objects.active())
    if len(branches) > 1:
        data["department"] = [
            {
                "@type": "Restaurant", "name": f"{site.name} — {b.name}", "telephone": b.phone or site.phone,
                "address": {"@type": "PostalAddress", "streetAddress": b.address, "addressCountry": "UZ"},
                "geo": {"@type": "GeoCoordinates", "latitude": float(b.latitude), "longitude": float(b.longitude)},
            }
            for b in branches
        ]
    return data


def healthz_view(request):
    """
    /healthz/ — Docker / monitoring uchun: baza va kesh javob beryaptimi. 200 — hammasi joyida, 503 — muammo.
    /healthz/?deep=1 — qo'shimcha: bot, kuryer boti va scheduler oxirgi 5 daqiqada signal berganmi (Redis kerak).
    Ichki ma'lumot (xato matni) tashqariga chiqarilmaydi, faqat qaysi qism ishlamayotgani.
    """
    from django.core.cache import cache
    from django.db import connections
    from django.http import JsonResponse

    checks = {}
    for alias in ("default",):
        try:
            with connections[alias].cursor() as cursor:
                cursor.execute("SELECT 1")
            checks[alias] = "ok"
        except Exception:  # noqa: BLE001
            checks[alias] = "error"
    try:
        cache.set("healthz", 1, 5)
        checks["cache"] = "ok" if cache.get("healthz") == 1 else "error"
    except Exception:  # noqa: BLE001
        checks["cache"] = "error"
    if request.GET.get("deep"):
        # Tashqi uptime monitor uchun: bot, kuryer boti va scheduler ham tirikmi (apps/core/monitoring.py)
        from apps.core.monitoring import process_status

        checks.update(process_status())
    ok = all(v == "ok" for v in checks.values())
    response = JsonResponse({"ok": ok, **checks}, status=200 if ok else 503)
    response["Cache-Control"] = "no-store"
    return response


def robots_txt_view(request):
    """robots.txt: xodimlar paneli, API va shaxsiy sahifalar indekslanmaydi; sitemap manzili."""
    from django.http import HttpResponse
    from django.urls import reverse

    # Admin manzili (settings.ADMIN_URL) bu yerda ataylab yo'q — robots.txt uni oshkor qilib qo'ymasin
    private = ["/dashboard/", "/staff/", "/api/", "/auth/", "/profile/", "/orders/", "/webapp/"]
    lines = ["User-agent: *"]
    for path in private:
        lines.append(f"Disallow: {path}")
        lines.append(f"Disallow: /*{path}")  # /ru/dashboard/, /en/api/ ...
    lines += ["Allow: /", "", f"Sitemap: {request.build_absolute_uri(reverse('sitemap'))}", ""]
    return HttpResponse("\n".join(lines), content_type="text/plain; charset=utf-8")


class LegalPageView(TemplateView):
    """/oferta/ va /maxfiylik/ — huquqiy hujjatlar (admin panelda tahrirlanadi, apps.core.models.LegalPage)."""

    template_name = "core/legal.html"
    kind = None

    def get_context_data(self, **kwargs):
        from django.shortcuts import get_object_or_404

        from .models import LegalPage

        ctx = super().get_context_data(**kwargs)
        ctx["page"] = get_object_or_404(LegalPage, kind=self.kind)
        return ctx

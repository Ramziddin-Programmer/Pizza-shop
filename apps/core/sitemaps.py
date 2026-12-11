"""sitemap.xml: bosh sahifa va har bir taom sahifasi — uch tilda (hreflang alternates bilan)."""
from django.contrib.sitemaps import Sitemap
from django.urls import reverse

from apps.catalog.models import Product


class HomeSitemap(Sitemap):
    i18n = True
    alternates = True
    x_default = True
    changefreq = "daily"
    priority = 1.0

    def items(self):
        return ["core:home"]

    def location(self, item):
        return reverse(item)


class ProductSitemap(Sitemap):
    i18n = True
    alternates = True
    x_default = True
    changefreq = "weekly"
    priority = 0.8

    def items(self):
        return Product.objects.published().order_by("sort_order", "pk")

    def location(self, obj):
        return reverse("catalog:product", args=[obj.slug])

    def lastmod(self, obj):
        return obj.updated_at


SITEMAPS = {"home": HomeSitemap, "products": ProductSitemap}

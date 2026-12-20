from django.conf import settings
from django.conf.urls.i18n import i18n_patterns
from django.contrib import admin
from django.urls import include, path, re_path
from django.views.i18n import JavaScriptCatalog

admin.site.site_header = "PizzaShop boshqaruv paneli"
admin.site.site_title = "PizzaShop Admin"
admin.site.index_title = "Boshqaruv"


from django.contrib.admin.forms import AdminAuthenticationForm  # noqa: E402
from django.utils.translation import gettext_lazy as _  # noqa: E402


class PizzaAdminLoginForm(AdminAuthenticationForm):
    """Admin kirish oynasi: User.username ning verbose_name i "Username" (inglizcha) — kirish oynasida "Login" ko'rinsin."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["username"].label = _("Login")


admin.site.login_form = PizzaAdminLoginForm

from django.contrib.sitemaps.views import sitemap  # noqa: E402
from django.views.decorators.cache import cache_page  # noqa: E402

from apps.core.sitemaps import SITEMAPS  # noqa: E402
from apps.core.views import healthz_view, robots_txt_view  # noqa: E402
from apps.core.pwa import manifest_view, offline_view, service_worker_view  # noqa: E402

# Tilga bog'liq bo'lmagan manzillar
urlpatterns = [
    path("healthz/", healthz_view, name="healthz"),
    path("robots.txt", robots_txt_view, name="robots"),
    path("sitemap.xml", cache_page(3600)(sitemap), {"sitemaps": SITEMAPS}, name="sitemap"),
    # PWA: service worker butun sayt uchun ishlashi kerak — shuning uchun ildizda (/sw.js), /static/ da emas
    path("sw.js", service_worker_view, name="service_worker"),
    path("manifest.webmanifest", manifest_view, name="manifest"),
    path("offline/", offline_view, name="offline"),
    path(settings.ADMIN_URL, admin.site.urls),  # standart /admin/ emas — .env DJANGO_ADMIN_URL
    path("i18n/", include("django.conf.urls.i18n")),  # set_language (POST)
]

# Tilga bog'liq sahifalar: o'zbekcha — prefikssiz (/), ruscha — /ru/, inglizcha — /en/
urlpatterns += i18n_patterns(
    # Faqat loyihaning o'z JS matnlari (locale/*/djangojs.po); admin matnlari kerak emas
    path("jsi18n/", JavaScriptCatalog.as_view(domain="djangojs", packages=["apps.core"]), name="javascript-catalog"),
    path("", include("apps.core.urls")),
    path("", include("apps.accounts.urls")),
    path("", include("apps.dashboard.urls")),
    path("", include("apps.orders.urls")),
    path("", include("apps.catalog.urls")),
    # Keyingi bosqichlarda: live status, payments (Click/Payme)
    prefix_default_language=False,
)

if settings.SERVE_MEDIA:
    from apps.core.dev_media import serve_media

    # Faqat DEBUG yoki SERVE_MEDIA=True (bitta kompyuter + tunnel). Productionda media'ni Caddy / nginx beradi.
    # Range qo'llab-quvvatlaydi → video seeking ishlaydi
    urlpatterns += [re_path(r"^media/(?P<path>.+)$", serve_media)]
# Xato sahifalari (DEBUG=False da): templates/404.html va templates/500.html — Django standart handler'lari o'zi topadi

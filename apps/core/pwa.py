"""
PWA (telefon ekraniga "ilova" sifatida o'rnatish):
  /manifest.webmanifest — nomi, ikonkalar, ranglar, tezkor havolalar;
  /sw.js               — service worker: oflayn sahifa, statik fayllar keshi, push-bildirishnomalar;
  /offline/            — internet yo'q bo'lganda ko'rsatiladigan sahifa.
"""
from django.http import JsonResponse
from django.shortcuts import render
from django.templatetags.static import static
from django.views.decorators.cache import cache_control

from .context_processors import asset_version
from .models import SiteSettings


@cache_control(no_cache=True, max_age=0)
def service_worker_view(request):
    response = render(
        request, "pwa/sw.js",
        {"version": asset_version(request)["asset_v"], "icon": static("img/icons/icon-192.png")},
        content_type="application/javascript; charset=utf-8",
    )
    response["Service-Worker-Allowed"] = "/"
    return response


@cache_control(max_age=3600)
def manifest_view(request):
    site = SiteSettings.load()
    icon = lambda name: static(f"img/icons/{name}")  # noqa: E731
    data = {
        "name": site.name,
        "short_name": site.name[:12],
        "description": "Pizza delivery · Pitsa yetkazib berish · Доставка пиццы",
        "start_url": "/?source=pwa",
        "scope": "/",
        "display": "standalone",
        "orientation": "portrait",
        "background_color": "#1E0C00",
        "theme_color": "#1E0C00",
        "lang": "uz",
        "categories": ["food", "shopping"],
        "icons": [
            {"src": icon("icon-192.png"), "sizes": "192x192", "type": "image/png", "purpose": "any"},
            {"src": icon("icon-512.png"), "sizes": "512x512", "type": "image/png", "purpose": "any"},
            {"src": icon("maskable-512.png"), "sizes": "512x512", "type": "image/png", "purpose": "maskable"},
        ],
        "shortcuts": [
            {"name": "Menyu", "url": "/#menu", "icons": [{"src": icon("icon-192.png"), "sizes": "192x192"}]},
            {"name": "Buyurtmalarim", "url": "/profile/", "icons": [{"src": icon("icon-192.png"), "sizes": "192x192"}]},
        ],
    }
    return JsonResponse(data, content_type="application/manifest+json", json_dumps_params={"ensure_ascii": False})


def offline_view(request):
    return render(request, "pwa/offline.html", {"site": SiteSettings.load()})

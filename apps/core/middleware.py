"""
Xavfsizlik sarlavhalari: Content-Security-Policy (CSP) va Telegram Mini App iframe ruxsati.
"""
import secrets

from django.conf import settings

FRAME_ANCESTORS = "frame-ancestors 'self' https://web.telegram.org https://*.telegram.org"


def build_csp(nonce: str) -> str:
    """
    To'liq CSP. Inline <script> lar faqat shu so'rovning nonce'i bilan ishlaydi — HTML ga kiritib yuborilgan
    begona <script> / onerror="..." (XSS) bajarilmaydi.
      - 'unsafe-eval' — Alpine.js ifodalari (x-data, @click) new Function orqali ishlaydi, usiz sayt ishlamaydi;
      - unpkg.com — Leaflet (xarita), telegram.org — Telegram Mini App skripti;
      - tile.openstreetmap.org — xarita plitkalari, OSRM / Nominatim — marshrut va manzil qidirish.
    Qo'shimcha manbalar kerak bo'lsa: .env → CSP_EXTRA_SCRIPT_SRC / CSP_EXTRA_CONNECT_SRC / CSP_EXTRA_IMG_SRC (bo'sh joy bilan).
    """
    extra = lambda name: (" " + getattr(settings, name, "")).rstrip()  # noqa: E731
    return "; ".join([
        "default-src 'self'",
        f"script-src 'self' 'nonce-{nonce}' 'unsafe-eval' https://unpkg.com https://telegram.org{extra('CSP_EXTRA_SCRIPT_SRC')}",
        "style-src 'self' 'unsafe-inline' https://unpkg.com",
        f"img-src 'self' data: blob: https://*.tile.openstreetmap.org https://tile.openstreetmap.org https://unpkg.com{extra('CSP_EXTRA_IMG_SRC')}",
        "font-src 'self' data:",
        "media-src 'self' blob:",
        f"connect-src 'self' ws: wss: https://router.project-osrm.org https://nominatim.openstreetmap.org{extra('CSP_EXTRA_CONNECT_SRC')}",
        "frame-src 'self'",
        "worker-src 'self'",
        "manifest-src 'self'",
        "object-src 'none'",
        "base-uri 'self'",
        "form-action 'self'",
        FRAME_ANCESTORS,
    ])


class TelegramFrameMiddleware:
    """
    CSP va iframe himoyasi.
    X-Frame-Options faqat "DENY / SAMEORIGIN" ni biladi — Telegram iframe'ini alohida ruxsat etib bo'lmaydi.
    Shuning uchun uning o'rniga CSP frame-ancestors yuboriladi: o'zimiz + Telegram, boshqa saytlar — yo'q (clickjacking himoyasi saqlanadi).
    Har so'rovga yangi nonce: shablonlarda <script nonce="{{ request.csp_nonce }}">.
    settings.CSP_REPORT_ONLY=True — siyosat faqat kuzatiladi (brauzer konsolida ogohlantirish), bloklamaydi.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.csp_nonce = secrets.token_urlsafe(16)
        response = self.get_response(request)
        header = "Content-Security-Policy-Report-Only" if getattr(settings, "CSP_REPORT_ONLY", False) else "Content-Security-Policy"
        if "Content-Security-Policy" not in response.headers and header not in response.headers:
            response.headers[header] = build_csp(request.csp_nonce)
            if header != "Content-Security-Policy":
                response.headers["Content-Security-Policy"] = FRAME_ANCESTORS
        response.xframe_options_exempt = True  # XFrameOptionsMiddleware bu javobga sarlavha qo'shmaydi
        return response


class ReferralMiddleware:
    """
    "Do'stingni taklif qil": ?ref=KOD bilan kelgan mehmonning kodi sessiyada saqlanadi. Birinchi buyurtmada
    mijoz profiliga bog'lanadi (apps.orders.referral.attach_referrer).
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        code = request.GET.get("ref", "")
        if code and request.method == "GET":
            code = "".join(ch for ch in code.upper() if ch.isalnum())[:12]
            if code and hasattr(request, "session"):
                request.session["ref"] = code
        return self.get_response(request)


class PrivatePageCacheMiddleware:
    """
    Kirgan foydalanuvchiga qaytgan HTML sahifalar (ichida telefon, ism, kuryer buyurtmalari bo'lishi mumkin)
    brauzer / service worker keshiga yozilmaydi: Cache-Control: private, no-store.
    templates/pwa/sw.js no-store javoblarni oflayn keshga qo'ymaydi — umumiy telefonda keyingi odam ko'rolmaydi.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        user = getattr(request, "user", None)
        if (
            user is not None and user.is_authenticated
            and response.get("Content-Type", "").startswith("text/html")
        ):
            from django.utils.cache import patch_cache_control

            patch_cache_control(response, private=True, no_store=True)
        return response

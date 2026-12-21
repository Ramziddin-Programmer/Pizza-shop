from django.conf import settings
from django.urls import reverse
from django.urls.base import translate_url
from django.utils.translation import get_language

from .models import SiteSettings

LANG_SHORT = {"uz": "UZ", "ru": "RU", "en": "EN"}


def site(request):
    """Har bir shablonda `site` (ish vaqti, telefon...) va xodimning filiali (`staff_branch`) mavjud bo'ladi."""
    ctx = {"site": SiteSettings.load(), "vapid_public_key": settings.VAPID_PUBLIC_KEY,
           "customer_telegram_only": settings.CUSTOMER_TELEGRAM_ONLY}
    user = getattr(request, "user", None)
    if user is not None and user.is_authenticated and getattr(user, "branch_id", None):
        from apps.branches.models import Branch

        ctx["staff_branch"] = Branch.objects.filter(pk=user.branch_id).first()
    return ctx


def i18n_links(request):
    """
    - `languages`: til tanlash tugmasi uchun — har bir tilda AYNAN SHU sahifaning manzili (/ → /ru/ → /en/);
    - `anchor_base`: bosh sahifada "" (#menu), boshqa sahifalarda "/ru/" (→ /ru/#menu);
    - `auth_state`: Log in modali va navbar uchun boshlang'ich holat (JSON).
    """
    from apps.accounts.roles import panel_url, safe_next
    from apps.accounts.telegram_auth import bot_id
    from apps.accounts.views import user_payload

    current = get_language() or settings.LANGUAGE_CODE
    path = request.get_full_path()
    languages = [
        {
            "code": code,
            "short": LANG_SHORT.get(code, code.upper()),
            "name": name,
            "url": translate_url(path, code),
            "active": code == current,
        }
        for code, name in settings.LANGUAGES
    ]
    match = getattr(request, "resolver_match", None)
    is_home = bool(match and match.view_name == "core:home")

    user = getattr(request, "user", None)
    auth_state = {
        "user": user_payload(user) if user is not None else None,
        "panelUrl": panel_url(user) if user is not None and user.is_authenticated else None,
        "next": safe_next(request, request.GET.get("next")),
        "urls": {
            "login": reverse("accounts:login"),
            "phoneStart": reverse("accounts:phone_start"),
            "phoneVerify": reverse("accounts:phone_verify"),
            "signup": reverse("accounts:signup"),
            "passwordReset": reverse("accounts:password_reset"),
            "logout": reverse("accounts:logout"),
            "telegramWebapp": reverse("accounts:telegram_webapp"),
            "telegramWidget": reverse("accounts:telegram_widget"),
            "telegramContact": reverse("accounts:telegram_contact"),
            "telegramLinkStart": reverse("accounts:telegram_link_start"),
            "telegramLinkPoll": reverse("accounts:telegram_link_poll"),
            "google": reverse("accounts:google_login"),
        },
        # "Google bilan kirish" — ochiq OAuth Client ID (maxfiy emas); bo'sh bo'lsa tugma "tez orada"
        "googleClientId": settings.GOOGLE_CLIENT_ID or None,
        # SMS sandbox: kod kirish oynasi tepasida "[TEST] SMS kodingiz: XXXX" bo'lib ko'rinadi
        "smsTestMode": bool(getattr(settings, "SMS_TEST_MODE", False)),
        # Login Widget uchun botning ochiq ID si (tokenning ':' gacha qismi; maxfiy emas)
        "telegramBotId": bot_id() or None,
    }
    return {
        "languages": languages,
        "current_language": next(lang for lang in languages if lang["active"]) if any(l["active"] for l in languages) else languages[0],
        "anchor_base": "" if is_home else reverse("core:home"),
        "auth_state": auth_state,
    }


def checkout(request):
    """Savatcha (har sahifada bor) uchun: tariflar, chegirmalar, Baxtli soatlar, API manzillari."""
    from apps.orders.services import checkout_config

    from apps.orders.services import saved_cart_items

    config = checkout_config()
    # Shaxsiy savatcha: faqat kirgan mijozniki (mehmon uchun har doim bo'sh — brauzerda umumiy savatcha yo'q)
    user = getattr(request, "user", None)
    config["cart"] = saved_cart_items(user)
    config["cartOwner"] = user.pk if user is not None and user.is_authenticated and user.is_customer else None
    config["urls"] = {
        "quote": reverse("orders:quote"),
        "place": reverse("orders:place"),
        "cartSync": reverse("orders:cart_sync"),
        "favorite": reverse("catalog:favorite_toggle"),
        "review": reverse("catalog:review_create"),
        "recommendation": reverse("catalog:recommendation"),
        "profile": reverse("accounts:profile"),
        "otpSend": reverse("accounts:otp_send"),
        "otpVerify": reverse("accounts:otp_verify"),
        "pushSubscribe": reverse("orders:push_subscribe"),
        # {id} — buyurtmaning public_id si
        "track": reverse("orders:track", args=["00000000-0000-0000-0000-000000000000"]).replace("00000000-0000-0000-0000-000000000000", "{id}"),
        "status": reverse("orders:status", args=["00000000-0000-0000-0000-000000000000"]).replace("00000000-0000-0000-0000-000000000000", "{id}"),
        "reorder": reverse("orders:reorder", args=["00000000-0000-0000-0000-000000000000"]).replace("00000000-0000-0000-0000-000000000000", "{id}"),
        "cancel": reverse("orders:cancel", args=["00000000-0000-0000-0000-000000000000"]).replace("00000000-0000-0000-0000-000000000000", "{id}"),
        "rate": reverse("orders:rate", args=["00000000-0000-0000-0000-000000000000"]).replace("00000000-0000-0000-0000-000000000000", "{id}"),
    }
    return {"checkout_config": config}


_ASSETS = ("css/app.css", "js/app.js", "js/staff.js", "css/admin.css", "js/admin.js")


def asset_version(request):
    """
    `asset_v` — CSS/JS fayllarining oxirgi o'zgarish vaqti: havolalarga ?v=... qo'shiladi, shuning uchun
    fayl yangilanganda brauzer (telefon ham) keshdagi eski versiyani emas, yangisini yuklaydi.
    """
    from pathlib import Path

    from django.conf import settings

    base = Path(settings.BASE_DIR) / "static"
    stamps = []
    for name in _ASSETS:
        try:
            stamps.append(int((base / name).stat().st_mtime))
        except OSError:
            pass
    return {"asset_v": max(stamps, default=0)}


def active_orders(request):
    """
    Mijozning ochiq buyurtmalari — har sahifa pastidagi "Buyurtmangiz: ... · Kuzatish" paneli uchun.
    Mijoz kuzatish sahifasidan chiqib ketsa ham (sayt yoki Telegram Web App) qaytib kirganda buyurtmasini topadi
    va kuryerga aytadigan kodni ko'radi. Login bo'lgan mijoz — profil bo'yicha, aks holda sessiyadagi buyurtmalar.
    """
    user = getattr(request, "user", None)
    if user is not None and user.is_authenticated and getattr(user, "is_employee", False):
        return {}
    from apps.orders.models import Order
    from apps.orders.views import private_track_path

    if user is not None and user.is_authenticated:
        qs = Order.objects.filter(user=user)
    else:
        session = getattr(request, "session", None)
        ids = (session.get("my_orders") if session is not None else None) or []
        if not ids:
            return {}
        qs = Order.objects.filter(public_id__in=ids)
    orders = list(qs.exclude(status__in=Order.CLOSED_STATUSES).order_by("-created_at")[:3])
    if not orders:
        return {}
    show_code = getattr(settings, "DELIVERY_CODE_REQUIRED", True)
    return {
        "active_order_bar": [
            {
                "id": o.pk,
                "public_id": str(o.public_id),
                "status": o.status,
                "status_label": o.get_status_display(),
                "url": private_track_path(o),
                "code": o.delivery_code if show_code and o.delivery_code else "",
            }
            for o in orders
        ]
    }

"""Savatcha va checkout uchun JSON API (Alpine.js savatchasi chaqiradi)."""
import json

from django.conf import settings
from django.http import HttpResponse, JsonResponse
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from apps.accounts import otp
from apps.accounts.backends import normalize_phone
from apps.core.ratelimit import ratelimit

from .models import Order
from .services import CheckoutError, build_quote, place_order, save_cart_snapshot

MAX_JSON_BYTES = 50_000
MY_ORDERS_SESSION_KEY = "my_orders"  # mehmon (login qilmagan) mijozning buyurtmalari — o'zi bekor qilishi uchun


def remember_order(request, order) -> None:
    ids = [x for x in request.session.get(MY_ORDERS_SESSION_KEY, []) if x != str(order.public_id)]
    request.session[MY_ORDERS_SESSION_KEY] = (ids + [str(order.public_id)])[-20:]


def owns_order(request, order) -> bool:
    """Buyurtma egasi: kirgan mijozning o'zi yoki shu brauzerdan berilgan / egasining havolasi bilan ochilgan (sessiya)."""
    if order.user_id and request.user.is_authenticated and order.user_id == request.user.pk:
        return True
    return str(order.public_id) in request.session.get(MY_ORDERS_SESSION_KEY, [])


# ---------------------------------------------------------------- Kuzatish havolasining maxfiy qismi
# /orders/<uuid>/ — hamma uchun faqat holat. Manzil, kuryerning jonli joylashuvi va "To'ladim" — faqat egasiga
# (yoki xodimga). Telegram / push xabaridagi havolaga imzolangan kalit qo'shiladi (?k=...): mijoz uni Telegramning
# ichki brauzerida (boshqa sessiya) ochsa ham, kalit shu brauzerni buyurtma egasi sifatida eslab qoladi.
ACCESS_KEY_PARAM = "k"
_ACCESS_SALT = "orders.track-access"


def order_access_key(order) -> str:
    from django.core import signing

    return signing.Signer(salt=_ACCESS_SALT).sign(str(order.public_id)).rsplit(":", 1)[1]


def private_track_path(order) -> str:
    """Egasi uchun havola (imzolangan kalit bilan) — Telegram va push xabarlarida."""
    return f"{reverse('orders:track', args=[order.public_id])}?{ACCESS_KEY_PARAM}={order_access_key(order)}"


def grant_access_from_key(request, order) -> bool:
    """?k= to'g'ri bo'lsa — shu brauzer egasi sifatida eslab qolinadi."""
    from django.utils.crypto import constant_time_compare

    key = request.GET.get(ACCESS_KEY_PARAM) or ""
    if key and constant_time_compare(key, order_access_key(order)):
        remember_order(request, order)
        return True
    return False


def can_view_private(request, order) -> bool:
    """Manzil va kuryer xaritasini ko'rish: buyurtma egasi, biriktirilgan kuryer yoki shu filial xodimi."""
    if owns_order(request, order):
        return True
    user = request.user
    if not (user.is_authenticated and user.is_employee):
        return False
    from apps.branches.scope import can_access_order
    return order.courier_id == user.pk or can_access_order(user, order)


def read_json(request) -> dict:
    if len(request.body) > MAX_JSON_BYTES:
        return {}
    try:
        data = json.loads(request.body or b"{}")
    except (ValueError, UnicodeDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def staff_forbidden(request):
    """Xodim hisobidan buyurtma berib bo'lmaydi — mijoz hisobi kerak (qat'iy rollar ajratish)."""
    if request.user.is_authenticated and request.user.is_employee:
        return JsonResponse(
            {"ok": False, "errors": {"form": _("Staff accounts cannot place orders. Log in with a customer account.")}},
            status=403,
        )
    return None


@require_POST
@ratelimit("quote", limit=60, window=60)
def quote_view(request):
    """Narx hisobi: chegirmalar, promokod, yetkazish narxi, keshbek, jami."""
    if (denied := staff_forbidden(request)) is not None:
        return denied
    try:
        quote = build_quote(read_json(request), request.user)
    except CheckoutError as e:
        return JsonResponse({"ok": False, "errors": e.errors}, status=400)
    return JsonResponse({"ok": True, "quote": quote.as_json()})


@require_POST
@ratelimit("place", limit=10, window=60)
def place_order_view(request):
    if (denied := staff_forbidden(request)) is not None:
        return denied
    # Buyurtma faqat hisobga kirgan mijozdan (brauzer "Kirish / Ro'yxatdan o'tish" oynasini ochadi)
    if not request.user.is_authenticated:
        return JsonResponse(
            {"ok": False, "needLogin": True, "errors": {"form": _("Log in or sign up to place an order.")}}, status=401
        )
    data = read_json(request)
    # Soxta buyurtmalardan himoya: telefon SMS kod bilan tasdiqlangan bo'lishi kerak (apps.accounts.otp)
    phone = normalize_phone(data.get("phone") or "")
    if settings.CUSTOMER_TELEGRAM_ONLY:
        # SMS yo'q: hisob raqami Telegram'da tasdiqlangan bo'lishi shart (Telegram orqali kirish shuni ta'minlaydi)
        if request.user.is_customer and not (request.user.phone and request.user.phone_verified_at):
            return JsonResponse({"ok": False, "needLogin": True, "errors": {
                "form": _("Share your phone number in our Telegram bot to place an order.")}}, status=401)
        if request.user.is_customer:
            # Aloqa raqami — faqat hisobning Telegram'da tasdiqlangan raqami (saytda maydon o'zgartirib bo'lmaydi;
            # boshqa raqam yuborilsa ham e'tiborga olinmaydi — begona raqam bilan buyurtma yo'q)
            data["phone"] = request.user.phone
    elif settings.PHONE_VERIFICATION_REQUIRED and phone and not otp.is_verified(request, phone):
        return JsonResponse(
            {"ok": False, "needOtp": True, "errors": {"otp": _("Confirm your phone number with the SMS code.")}}, status=400
        )
    try:
        # Telegram Mini App orqali kirgan sessiya (accounts.views._telegram_login) → manba "Telegram Web App"
        source = Order.Source.TELEGRAM_WEBAPP if request.session.get("tg_webapp") else Order.Source.WEBSITE
        order = place_order(data, request.user, source=source, referral_code=request.session.get("ref"))
    except CheckoutError as e:
        return JsonResponse({"ok": False, "errors": e.errors}, status=400)
    remember_order(request, order)
    message = _("Order #%(id)s accepted! We will call you shortly.") % {"id": order.pk}
    pay_url = None
    if order.status == order.Status.PENDING_PAYMENT:
        # Karta / Click: to'lov sahifasi — filial kartasi raqami va Click havolasi
        pay_url = reverse("orders:pay", args=[order.public_id])
        message = _("Order #%(id)s created. Pay by card / Click — the order goes to the kitchen after the payment is confirmed.") % {"id": order.pk}
    if order.scheduled_at and order.delivery_type != order.DeliveryType.TABLE:
        message = _("Pre-order #%(id)s accepted for %(time)s.") % {
            "id": order.pk, "time": timezone.localtime(order.scheduled_at).strftime("%d.%m %H:%M")}
    return JsonResponse({
        "ok": True,
        "order": {
            "id": order.pk,
            "publicId": str(order.public_id),
            "trackUrl": reverse("orders:track", args=[order.public_id]),
            "total": float(order.total),
            "status": order.status,
            "orderType": order.delivery_type,
            "paymentMethod": order.payment_method,
            "payUrl": pay_url,
            "branch": order.branch.name if order.branch_id else None,
        },
        "message": message,
        "bonus": float(request.user.bonus_balance) if request.user.is_authenticated else None,
    }, status=201)


@require_POST
@ratelimit("cart-sync", limit=40, window=60)
def cart_sync_view(request):
    """Kirgan mijozning savatchasini saqlaydi ("tashlab ketilgan savatcha" eslatmasi uchun)."""
    if request.user.is_authenticated and request.user.is_customer:
        save_cart_snapshot(request.user, read_json(request).get("items"))
    return HttpResponse(status=204)

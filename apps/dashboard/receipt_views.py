"""
Chop etiladigan chek (80 mm termoprinter yoki oddiy printer) — oshxona va kuryer uchun.

    /dashboard/orders/<id>/receipt/          — ko'rish
    /dashboard/orders/<id>/receipt/?print=1  — ochilishi bilan chop etish oynasi

QR-kodlar (segno, SVG — tashqi servis yo'q):
  1) buyurtmani kuzatish sahifasi — mijoz skanerlab holatni ko'radi / baho qoldiradi;
  2) yetkazish manzili navigatorda — kuryer skanerlab yo'lga chiqadi (koordinata bo'lsa).
Ruxsat: oshxona / menejer — o'z filiali buyurtmalari, Super Admin — hammasi, kuryer — faqat o'ziga biriktirilganlari.
"""
import segno
from django.http import Http404
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.utils import timezone
from django.utils.safestring import mark_safe

from apps.accounts.models import User
from apps.accounts.permissions import role_required
from apps.branches.scope import can_access_order
from apps.core.models import SiteSettings
from apps.orders.models import Order

from .staff_views import KITCHEN_ROLES

RECEIPT_ROLES = (*KITCHEN_ROLES, User.Role.COURIER, User.Role.WAITER)


def qr_svg(data: str, scale: int = 3) -> str:
    """Inline SVG (chop etishda aniq chiqadi). Matn bizniki (URL) — xavfsiz."""
    return mark_safe(segno.make(data, error="m").svg_inline(scale=scale, border=2, dark="#000", light="#fff"))  # noqa: S308


def can_print(user, order) -> bool:
    if user.is_courier:
        return order.courier_id == user.pk
    return can_access_order(user, order)


@role_required(*RECEIPT_ROLES)
def receipt_view(request, pk: int):
    # courier — alohida so'rov (FK cheklovsiz)
    order = get_object_or_404(Order.objects.select_related("branch").prefetch_related("items", "courier"), pk=pk)
    if not can_print(request.user, order):
        raise Http404
    track = request.build_absolute_uri(reverse("orders:track", args=[order.public_id]))
    links = order.map_links if order.delivery_type == Order.DeliveryType.DELIVERY else None
    route = links["yandex_route"] if links else None
    return render(request, "dashboard/receipt.html", {
        "order": order,
        "items": list(order.items.all()),
        "site": SiteSettings.load(),
        "qr_track": qr_svg(track),
        "qr_route": qr_svg(route) if route else None,
        "track_url": track,
        "printed_at": timezone.localtime(),
        "auto_print": request.GET.get("print") == "1",
        "is_delivery": order.delivery_type == Order.DeliveryType.DELIVERY,
        "cash_due": order.payment_method == Order.PaymentMethod.CASH and order.payment_status != Order.PaymentStatus.PAID,
    })

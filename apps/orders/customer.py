"""
Mijoz uchun: jonli buyurtma kuzatuvi (progress-bar), "O'tgan safargidek" (1-Click Reorder), shaxsiy kabinet.
"""
from datetime import date

from django.contrib.auth.decorators import login_required
from django.db.models import Prefetch
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.http import require_GET, require_POST
from django.views.generic import TemplateView

from apps.accounts.permissions import RoleRequiredMixin
from apps.catalog.models import Favorite, Product, ProductReview
from apps.core.models import SiteSettings

from apps.core.ratelimit import ratelimit

from .loyalty import birthday_active, loyalty_status
from .models import Order, OrderRating, OrderStatusHistory

STEP_ICONS = {"accepted": "✅", "cooking": "👨‍🍳", "ready": "📦", "on_the_way": "🛵", "delivered": "🏁"}


def cart_item(product, size, ingredients=(), qty=1, *, half=None, half_size=None, dough="") -> dict:
    """Brauzer savatchasi elementi (static/js/app.js → Alpine.store('cart') bilan bir xil tuzilma)."""
    ids = [] if half else sorted(i.pk for i in ingredients)
    dough = dough if size.size_cm else ""
    extras = [] if half else [i.name for i in ingredients]
    if dough == "thin":
        extras.insert(0, _("thin dough"))
    base = max(size.price, half_size.price) if half and half_size else size.price
    return {
        "key": f"{product.pk}:{size.pk}:{','.join(map(str, ids))}:{half.pk if half else ''}:{dough}",
        "productId": product.pk,
        "sizeId": size.pk,
        "ingredientIds": ids,
        "halfProductId": half.pk if half else None,
        "dough": dough,
        "name": f"½ {product.name} + ½ {half.name}" if half else product.name,
        "image": product.image.url if product.image else "",
        "sizeLabel": f"{size.size_cm} {_('cm')}" if size.size_cm else size.display_name,
        "extras": extras,
        "unitPrice": float(base + (0 if half else sum((i.price for i in ingredients), 0))),
        "basePrice": float(base),
        "isPizza": bool(size.size_cm),
        "qty": qty,
    }


def order_status_payload(order) -> dict:
    """Kuzatish sahifasi va kabinet uchun: qadamlar, vaqtlari, kuryer."""
    times = {}
    for h in order.status_history.all():
        times.setdefault(h.new_status, h.created_at)
    times.setdefault(Order.Status.ACCEPTED, order.created_at)
    steps = []
    for i, status in enumerate(order.status_flow):
        label = Order.Status(status).label
        if status == Order.Status.READY and order.delivery_type != Order.DeliveryType.DELIVERY:
            label = _("Ready for pickup")
        at = times.get(status) if i < order.status_step else None
        steps.append({
            "status": status, "label": label, "icon": STEP_ICONS[str(status)],
            "time": timezone.localtime(at).strftime("%H:%M") if at else None,
        })
    return {
        "id": order.pk,
        "publicId": str(order.public_id),
        "status": order.status,
        "statusLabel": order.get_status_display(),
        "step": order.status_step,
        "steps": steps,
        "active": order.is_active,
        "cancelled": order.status == Order.Status.CANCELLED,
        "pendingPayment": order.status == Order.Status.PENDING_PAYMENT,
        "deliveryType": order.delivery_type,
        "courier": order.courier.first_name or order.courier.display_name if order.courier_id else None,
        "scheduledAt": timezone.localtime(order.scheduled_at).strftime("%d.%m %H:%M") if order.scheduled_at else None,
        "total": float(order.total),
        "bonusEarned": float(order.bonus_earned),
    }


def _order_qs():
    return Order.objects.select_related("branch", "rating").prefetch_related(
        "courier", "items", Prefetch("status_history", queryset=OrderStatusHistory.objects.order_by("created_at"))
    )


def _rating_of(order):
    try:
        return order.rating
    except OrderRating.DoesNotExist:
        return None


def tracker_for(request, order) -> dict:
    """order_status_payload + shu brauzerga tegishli amallar: bekor qilish, baholash (faqat buyurtma egasiga)."""
    from .views import owns_order

    data = order_status_payload(order)
    owner = owns_order(request, order)
    rating = _rating_of(order)
    data.update(
        isOwner=owner,
        canCancel=owner and order.customer_can_cancel,
        canRate=owner and order.status == Order.Status.DELIVERED and rating is None,
        rated=rating.rating if rating else None,
        hasCourier=bool(order.courier_id and order.delivery_type == Order.DeliveryType.DELIVERY),
    )
    return data


class TrackOrderView(TemplateView):
    """/orders/<public_id>/ — havola bo'yicha ochiladi (UUID taxmin qilib bo'lmaydi), login shart emas."""

    template_name = "orders/track.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        from .views import can_view_private, grant_access_from_key

        order = get_object_or_404(_order_qs(), public_id=kwargs["public_id"])
        grant_access_from_key(self.request, order)
        order.tracker = tracker_for(self.request, order)
        from django.conf import settings

        ctx.update(order=order, tracker=order.tracker, private=can_view_private(self.request, order),
                   delivery_code_required=getattr(settings, "DELIVERY_CODE_REQUIRED", True))
        return ctx


@require_GET
def order_status_view(request, public_id):
    order = _order_qs().filter(public_id=public_id).first()
    if order is None:
        raise Http404
    return JsonResponse({"ok": True, "order": tracker_for(request, order)})


@require_POST
@ratelimit("order-cancel", limit=10, window=60)
def cancel_order_view(request, public_id):
    """
    Mijoz buyurtmani o'zi bekor qiladi — faqat oshxona boshlamaguncha (Qabul qilindi / To'lov kutilmoqda)
    va to'lanmagan bo'lsa. Ishlatilgan bonus va promokod Order._apply_status_effects da qaytariladi.
    """
    import json

    from django.db import transaction

    from .views import owns_order

    order = Order.objects.filter(public_id=public_id).first()
    if order is None:
        raise Http404
    if not owns_order(request, order):
        return JsonResponse({"ok": False, "errors": {"form": _("Only the customer who placed the order can cancel it.")}}, status=403)
    try:
        reason = str(json.loads(request.body or b"{}").get("reason") or "").strip()[:200]
    except (ValueError, AttributeError):
        reason = ""
    with transaction.atomic():
        locked = Order.objects.select_for_update().get(pk=order.pk)
        if not locked.customer_can_cancel:
            return JsonResponse({"ok": False, "errors": {"form": _(
                "The kitchen has already started cooking or the order is paid — please call us to cancel it."
            )}}, status=400)
        note = "Mijoz bekor qildi" + (f": {reason}" if reason else "")
        changed = locked.set_status(Order.Status.CANCELLED, changed_by=request.user if request.user.is_authenticated else None, note=note)
    if changed:
        from apps.notifications import telegram

        branch = f" · {locked.branch.name}" if locked.branch_id else ""
        telegram.notify_staff(f"❌ Buyurtma <b>#{locked.pk}</b>{branch}: mijozning o'zi bekor qildi." + (f"\nSabab: {reason}" if reason else ""))
    fresh = _order_qs().get(pk=order.pk)
    return JsonResponse({"ok": True, "order": tracker_for(request, fresh), "message": _("The order was cancelled.")})


@require_POST
@ratelimit("order-rate", limit=10, window=60)
def rate_order_view(request, public_id):
    """Yetkazilgan buyurtmani baholash: {rating 1-5, courierRating 1-5|null, tags [...], comment}."""
    import json

    from django.db import IntegrityError

    from .views import owns_order

    order = Order.objects.select_related("branch").filter(public_id=public_id).first()
    if order is None:
        raise Http404
    if not owns_order(request, order):
        return JsonResponse({"ok": False, "errors": {"form": _("Only the customer who placed the order can rate it.")}}, status=403)
    if order.status != Order.Status.DELIVERED:
        return JsonResponse({"ok": False, "errors": {"form": _("You can rate the order after it is delivered.")}}, status=400)
    try:
        data = json.loads(request.body or b"{}")
        rating = int(data.get("rating"))
    except (ValueError, TypeError, AttributeError):
        rating = 0
    if not 1 <= rating <= 5:
        return JsonResponse({"ok": False, "errors": {"rating": _("Choose from 1 to 5 stars.")}}, status=400)
    has_courier = bool(order.courier_id and order.delivery_type == Order.DeliveryType.DELIVERY)
    try:
        courier_rating = int(data.get("courierRating")) if has_courier and data.get("courierRating") else None
    except (TypeError, ValueError):
        courier_rating = None
    if courier_rating is not None and not 1 <= courier_rating <= 5:
        courier_rating = None
    tags = [t for t in (data.get("tags") or []) if isinstance(t, str) and t in OrderRating.TAGS][:8]
    comment = str(data.get("comment") or "").strip()[:1000]
    try:
        rate = OrderRating.objects.create(
            order=order, user=order.user if order.user_id else None, rating=rating,
            courier_id=order.courier_id if has_courier else None, courier_rating=courier_rating,
            tags=list(dict.fromkeys(tags)), comment=comment,
        )
    except IntegrityError:
        return JsonResponse({"ok": False, "errors": {"form": _("You have already rated this order.")}}, status=400)
    if rating <= 3 or (courier_rating is not None and courier_rating <= 2):
        from apps.notifications import telegram

        stars = "★" * rating + "☆" * (5 - rating)
        lines = [f"⚠️ Past baho: buyurtma <b>#{order.pk}</b>" + (f" · {order.branch.name}" if order.branch_id else ""), f"Buyurtma: {stars}"]
        if courier_rating is not None:
            lines.append(f"Kuryer: {'★' * courier_rating}{'☆' * (5 - courier_rating)}")
        if rate.tag_labels:
            lines.append("Teglar: " + ", ".join(rate.tag_labels))
        if comment:
            from html import escape

            lines.append(f"Izoh: {escape(comment)}")
        lines.append(f"Mijoz: {order.customer_name} {order.phone}")
        telegram.notify_staff("\n".join(lines))
    return JsonResponse({"ok": True, "rated": rating, "message": _("Thank you for your feedback!")}, status=201)


@require_POST
def reorder_view(request, public_id):
    """O'tgan safargidek: buyurtmadagi taomlar (hozir bor bo'lganlari) savatcha elementlari sifatida qaytadi."""
    if not request.user.is_authenticated:
        return JsonResponse({"ok": False, "errors": {"form": _("Log in to repeat an order.")}}, status=403)
    order = get_object_or_404(Order.objects.prefetch_related("items"), public_id=public_id, user=request.user)
    items, skipped = [], 0
    for item in order.items.all():
        if item.is_gift:
            continue
        product = (
            Product.objects.orderable().filter(pk=item.product_id).prefetch_related("sizes", "allowed_ingredients").first()
            if item.product_id else None
        )
        if product is None:
            skipped += 1
            continue
        sizes = list(product.sizes.all())
        size = next((s for s in sizes if s.display_name == item.size_label), None) or product.default_size
        if size is None:
            skipped += 1
            continue
        allowed = {i.pk: i for i in product.allowed_ingredients.all() if i.is_available}
        ingredients = [allowed[x["id"]] for x in item.extras if x.get("id") in allowed]
        half = half_size = None
        if item.half_product_id:
            half = Product.objects.orderable().filter(pk=item.half_product_id).prefetch_related("sizes").first()
            half_size = next((s for s in half.sizes.all() if s.size_cm == size.size_cm), None) if half else None
            if half_size is None:
                skipped += 1
                continue
        items.append(cart_item(product, size, ingredients, item.quantity, half=half, half_size=half_size, dough=item.dough))
    if not items:
        return JsonResponse({"ok": False, "errors": {"form": _("These dishes are no longer available.")}}, status=400)
    return JsonResponse({"ok": True, "items": items, "skipped": skipped})


class ProfileView(RoleRequiredMixin, TemplateView):
    """Mijoz kabineti: jonli buyurtmalar, tarix (qayta buyurtma, sharh), bepul pitsa, tug'ilgan kun, sevimlilar."""

    template_name = "accounts/profile.html"

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated and request.user.is_employee:
            from apps.accounts.roles import panel_url

            return redirect(panel_url(request.user) or "accounts:staff_login")
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        user = self.request.user
        site = SiteSettings.load()
        orders = list(_order_qs().filter(user=user)[:30])
        reviewed = set(ProductReview.objects.filter(user=user).values_list("order_id", "product_id"))
        for o in orders:
            o.tracker = tracker_for(self.request, o)
            o.reviewable = [
                i for i in o.items.all()
                if o.status == Order.Status.DELIVERED and i.product_id and (o.pk, i.product_id) not in reviewed
            ]
        favorites = []
        for fav in Favorite.objects.filter(user=user).select_related("product").prefetch_related("product__sizes"):
            size = fav.product.default_size
            if size is not None:
                favorites.append({
                    "product": fav.product,
                    "price": size.price,
                    "available": fav.product.is_available and fav.product.is_active,
                    "item": cart_item(fav.product, size),
                })
        referral_link = None
        if user.referral_code:
            from django.conf import settings as dj_settings

            base = (dj_settings.SITE_URL or self.request.build_absolute_uri("/")).rstrip("/")
            referral_link = f"{base}/?ref={user.referral_code}"
        ctx.update(
            referral_link=referral_link,
            referral_count=user.referrals.count(),
            referral_rewarded=user.referrals.filter(referral_rewarded=True).count(),
            panel="account",
            active_orders=[o for o in orders if o.is_active],
            orders=orders,
            loyalty=loyalty_status(user, site),
            birthday_now=birthday_active(user, site),
            site_settings=site,
            favorites=favorites,
            favorites_data=[f["item"] for f in favorites],
        )
        return ctx


@login_required
@require_POST
def set_birthday_view(request):
    """Tug'ilgan sana bir marta kiritiladi (chegirmani suiiste'mol qilmaslik uchun); o'zgartirish — admin orqali."""
    user = request.user
    from django.contrib import messages

    if user.birth_date:
        messages.error(request, _("Your birth date is already set. Contact us to change it."))
        return redirect("accounts:profile")
    try:
        value = date.fromisoformat(request.POST.get("birth_date", ""))
    except ValueError:
        value = None
    today = timezone.localdate()
    if value is None or not (today.year - 110 <= value.year <= today.year - 5) or value > today:
        messages.error(request, _("Enter a valid birth date."))
    else:
        user.birth_date = value
        user.save(update_fields=["birth_date"])
        messages.success(request, _("Saved! We will send you a birthday discount."))
    return redirect("accounts:profile")


@login_required
@require_POST
def delete_account_view(request):
    """Mijoz o'z profilini o'chiradi: profil o'chadi, buyurtmalar anonim holda qoladi (apps.accounts.deletion)."""
    from django.contrib import messages
    from django.contrib.auth import logout

    from apps.accounts.deletion import AccountDeletionError, active_orders_count, delete_customer_account

    user = request.user
    if not user.is_customer:
        raise Http404
    if request.POST.get("confirm") != "yes":
        messages.error(request, _("Tick the box to confirm that you want to delete your account."))
        return redirect("accounts:profile")
    if active_orders_count(user):
        messages.error(request, _("You have an active order. You can delete your account after it is delivered or cancelled."))
        return redirect("accounts:profile")
    try:
        delete_customer_account(user, request=request)
    except AccountDeletionError:
        messages.error(request, _("The account could not be deleted. Please contact us."))
        return redirect("accounts:profile")
    logout(request)
    messages.success(request, _("Your account and personal data have been deleted."))
    return redirect("core:home")


# ---------------------------------------------------------------- Jonli kuryer xaritasi va karta / Click to'lovi

def _courier_visible(order) -> bool:
    """Mijozga kuryerning joylashuvi faqat kuryer buyurtmani olib yo'lga chiqqanda ko'rsatiladi."""
    return bool(
        order.courier_id and order.delivery_type == Order.DeliveryType.DELIVERY
        and (order.status == Order.Status.ON_THE_WAY or (order.status == Order.Status.READY and order.picked_up_at))
    )


@require_GET
def courier_location_view(request, public_id):
    """/api/orders/<public_id>/courier/ — kuzatish sahifasidagi xarita (har ~5 s). Faqat buyurtma egasi yoki xodim."""
    from apps.branches.models import CourierLocation

    from .views import can_view_private

    order = Order.objects.select_related("branch").filter(public_id=public_id).first()
    if order is None:
        raise Http404
    if not can_view_private(request, order):
        # Mijoz manzili va kuryerning joylashuvi — begona odamga (havola tarqalib ketgan bo'lsa ham) ko'rsatilmaydi
        return JsonResponse({"ok": False, "errors": {"form": _("Only the customer who placed the order can see the map.")}}, status=403)
    data = {
        "ok": True,
        "status": order.status,
        "active": order.is_active,
        "dest": {"lat": float(order.latitude), "lng": float(order.longitude)} if order.latitude is not None else None,
        "branch": {"name": order.branch.name, **order.branch.coords} if order.branch_id else None,
        "courier": None,
    }
    if _courier_visible(order):
        loc = CourierLocation.objects.filter(courier_id=order.courier_id).first()
        courier = order.courier
        if loc is not None and courier is not None:
            data["courier"] = {
                "name": courier.first_name or courier.display_name,
                "lat": float(loc.latitude), "lng": float(loc.longitude),
                "updatedAt": timezone.localtime(loc.updated_at).isoformat(), "fresh": loc.is_fresh,
            }
    response = JsonResponse(data)
    response["Cache-Control"] = "no-store"
    return response


class PaymentView(TemplateView):
    """
    /orders/<public_id>/pay/ — Karta / Click: summa, filialning karta raqami (Super Admin kiritgan) va Click havolasi.
    Mijoz o'tkazib "To'ladim" bosadi → menejer kartaga tushganini tekshirib tasdiqlaydi.
    """

    template_name = "orders/pay.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        from .views import owns_order

        order = get_object_or_404(Order.objects.select_related("branch"), public_id=kwargs["public_id"])
        ctx.update(order=order, branch=order.branch, tracker=order_status_payload(order), is_owner=owns_order(self.request, order))
        return ctx


@require_POST
@ratelimit("pay-claim", limit=10, window=60)
def payment_claim_view(request, public_id):
    """Mijoz: "To'ladim" — menejerga xabar (to'lov tasdiqlanmaguncha buyurtma oshxonaga tushmaydi). Faqat buyurtma egasi."""
    from .views import owns_order

    order = get_object_or_404(Order, public_id=public_id)
    if not owns_order(request, order):
        from django.contrib import messages

        messages.error(request, _("Only the customer who placed the order can confirm the payment."))
        return redirect("orders:pay", public_id=order.public_id)
    if order.status == Order.Status.PENDING_PAYMENT and not order.payment_claimed_at:
        order.payment_claimed_at = timezone.now()
        order.save(update_fields=["payment_claimed_at", "updated_at"])
        from apps.notifications import telegram

        branch = f" · {order.branch.name}" if order.branch_id else ""
        telegram.notify_staff(
            f"💳 Buyurtma <b>#{order.pk}</b>{branch}: mijoz {order.get_payment_method_display()} orqali "
            f"<b>{telegram.money(order.total)} so'm</b> to'laganini bildirdi. Kartani tekshirib, panelda tasdiqlang."
        )
    return redirect("orders:pay", public_id=order.public_id)

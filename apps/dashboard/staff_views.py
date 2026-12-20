"""
2-bosqich: jonli xodim panellari (sahifa AJAX polling orqali o'zi yangilanadi).
  - Oshxona ekrani (KDS) — Oshpaz, Menejer, Super Admin: yangi buyurtmalar, taymer, "🔥 Boshlash" / "✅ Tayyor";
  - Kuryer — Online/Offline, o'z buyurtmalari, "📦 Olib ketdim" → "🛵 Yo'ldaman" → "✅ Yetkazdim", kunlik hisobot;
  - Menejer — kuryerlar holati (Offline / Bo'sh / Yo'lda), kuryer biriktirish, 2+1 va Baxtli soatlar kalitlari;
  - Ombor — masalliqlar qoldig'i, kirim, avtomatik stop-list.
Holat har doim Order.set_status orqali o'zgaradi: tarix, Audit Log, ombor, pul amallari va Telegram xabarlari bir joyda.
"""
import json
from datetime import datetime, time, timedelta
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.db.models import Count, F, Q, Sum
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.http import require_GET, require_POST
from django.views.generic import TemplateView

from apps.accounts.models import User
from apps.accounts.permissions import RoleRequiredMixin, role_required
from apps.audit.models import AuditLog
from apps.audit.services import log_action
from apps.branches.models import Branch, CourierLocation
from apps.branches.scope import branch_for, can_access_order, scope_orders
from apps.branches.services import (
    accept_deadline, assign_courier, assign_waiting, courier_accept, courier_decline, courier_locations,
)
from apps.catalog import inventory
from apps.catalog.models import BranchProductStop, Ingredient, IngredientStock, Product, ProductSize, RecipeItem
from apps.core.models import SiteSettings
from apps.notifications import telegram
from apps.orders.models import HappyHour, Order, OrderStatusHistory

KITCHEN_ROLES = (User.Role.COOK, User.Role.COOK_ASSISTANT, User.Role.MANAGER, User.Role.SUPER_ADMIN)
MANAGER_ROLES = (User.Role.MANAGER, User.Role.SUPER_ADMIN)
KITCHEN_TARGET_MINUTES = 15  # shundan oshsa kartochka qizil
PREORDER_SHOW_BEFORE = timedelta(minutes=45)  # oldindan buyurtma oshxonada shuncha oldin chiqadi


def _body(request) -> dict:
    try:
        data = json.loads(request.body or b"{}")
        return data if isinstance(data, dict) else {}
    except (ValueError, UnicodeDecodeError):
        return {}


def _int_id(value) -> int | None:
    """So'rovdan kelgan ID: faqat musbat butun son, aks holda None (``pk="abc"`` Django'da ValueError → 500 berardi)."""
    try:
        n = int(str(value).strip())
    except (TypeError, ValueError):
        return None
    return n if n > 0 else None


def _err(message, status=400):
    return JsonResponse({"ok": False, "error": message}, status=status)


def _iso(dt):
    return timezone.localtime(dt).isoformat() if dt else None


def _status_times(orders) -> dict:
    """{order_id: {status: birinchi marta o'tgan vaqti}}"""
    times = {}
    for h in OrderStatusHistory.objects.filter(order__in=orders).order_by("created_at"):
        times.setdefault(h.order_id, {}).setdefault(h.new_status, h.created_at)
    return times


def _items(order) -> list:
    return [
        {"name": i.product_name, "size": i.size_label, "qty": i.quantity, "extras": [x["name"] for x in i.extras or []], "gift": i.is_gift, "notes": i.notes}
        for i in order.items.all()
    ]


def _day_start(now=None):
    return timezone.make_aware(datetime.combine(timezone.localdate(now), time.min))


# ================================================================ Oshxona (KDS)

class KitchenView(RoleRequiredMixin, TemplateView):
    allowed_roles = KITCHEN_ROLES
    template_name = "dashboard/kitchen.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        branch = branch_for(self.request)
        ctx.update(
            panel="kitchen", target_minutes=KITCHEN_TARGET_MINUTES, branch=branch,
            branches=Branch.objects.all() if self.request.user.is_super_admin else None,
        )
        return ctx


def kitchen_payload(now=None, request=None) -> dict:
    now = now or timezone.now()
    base = scope_orders(Order.objects.all(), request) if request is not None else Order.objects.all()
    active = list(
        base.filter(status__in=(Order.Status.ACCEPTED, Order.Status.COOKING))
        .prefetch_related("items").order_by("created_at")
    )
    ready = list(
        base.filter(status=Order.Status.READY).prefetch_related("courier").prefetch_related("items").order_by("-updated_at")[:12]
    )
    times = _status_times(active + ready)
    queue, upcoming = [], []
    for o in active:
        t = times.get(o.pk, {})
        card = {
            "id": o.pk,
            "status": o.status,
            "type": o.delivery_type,
            "typeLabel": o.get_delivery_type_display(),
            "table": o.table_number,
            "items": _items(o),
            "comment": o.comment,
            "createdAt": _iso(o.created_at),
            "cookingAt": _iso(t.get(Order.Status.COOKING)),
            "scheduledAt": _iso(o.scheduled_at) if o.scheduled_at else None,
        }
        # Oldindan buyurtma vaqtiga hali uzoq bo'lsa — "Keyinroq" ro'yxatida
        if o.scheduled_at and o.status == Order.Status.ACCEPTED and o.scheduled_at - now > PREORDER_SHOW_BEFORE:
            upcoming.append(card)
        else:
            queue.append(card)
    return {
        "ok": True,
        "now": _iso(now),
        "queue": queue,
        "upcoming": upcoming,
        "ready": [
            {"id": o.pk, "type": o.delivery_type, "courier": o.courier.display_name if o.courier_id else None,
             "readyAt": _iso(times.get(o.pk, {}).get(Order.Status.READY))}
            for o in ready
        ],
        "lowStock": _low_stock(request),
    }


def _low_stock(request) -> list:
    """Oshxona ekrani: shu filialda tugagan / kam qolgan masalliqlar (Super Admin, filial tanlanmagan — hammasi)."""
    qs = IngredientStock.objects.select_related("ingredient", "branch").filter(Q(stock__lte=0) | Q(stock__lte=F("low_stock_threshold")))
    branch = branch_for(request) if request is not None else None
    if branch is not None:
        qs = qs.filter(branch=branch)
    elif request is not None and not request.user.is_super_admin:
        return []
    show_branch = branch is None
    return [
        {"name": (f"{s.branch.name}: " if show_branch else "") + s.ingredient.name, "stock": float(s.stock),
         "unit": s.ingredient.get_unit_display()}
        for s in qs[:8]
    ]


@require_GET
@role_required(*KITCHEN_ROLES)
def kitchen_feed(request):
    return JsonResponse(kitchen_payload(request=request))


@require_POST
@role_required(*KITCHEN_ROLES)
def kitchen_action(request):
    data = _body(request)
    order = Order.objects.filter(pk=_int_id(data.get("order"))).first()
    if order is None or not can_access_order(request.user, order):
        return _err(_("Order not found."), 404)
    action = data.get("action")
    if action == "start" and order.status == Order.Status.ACCEPTED:
        order.set_status(Order.Status.COOKING, changed_by=request.user, note=_("Kitchen"))
    elif action == "ready" and order.status in (Order.Status.ACCEPTED, Order.Status.COOKING):
        order.set_status(Order.Status.READY, changed_by=request.user, note=_("Kitchen"))
    else:
        return _err(_("Order #%(id)s: this action is no longer available.") % {"id": order.pk}, 409)
    return JsonResponse({**kitchen_payload(request=request), "message": _("Order #%(id)s: %(status)s") % {"id": order.pk, "status": order.get_status_display()}})


# ================================================================ Kuryer

GPS_ACCURACY_LIMIT_M = 5000  # undan noaniq koordinata (masalan, IP bo'yicha) qabul qilinmaydi


class CourierPanelView(RoleRequiredMixin, TemplateView):
    allowed_roles = (User.Role.COURIER,)
    template_name = "dashboard/courier.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx.update(panel="courier", courier_data=courier_payload(self.request.user))
        return ctx


def courier_report(user, now=None) -> dict:
    delivered = Order.objects.filter(courier=user, status=Order.Status.DELIVERED, updated_at__gte=_day_start(now))
    agg = delivered.aggregate(total=Sum("total"), tips=Sum("courier_tip"), fees=Sum("delivery_price"))
    cash = delivered.filter(payment_method=Order.PaymentMethod.CASH).aggregate(s=Sum("total"))["s"] or 0
    card = delivered.exclude(payment_method=Order.PaymentMethod.CASH).aggregate(s=Sum("total"))["s"] or 0
    # Kassaga topshirilishi kerak: yetkazilgan, naqd, hali menejer qabul qilmagan (kunidan qat'i nazar)
    due = Order.objects.filter(
        courier=user, status=Order.Status.DELIVERED, payment_method=Order.PaymentMethod.CASH, cash_handed_over=False,
    ).aggregate(s=Sum("total"), n=Count("id"))
    return {
        "count": delivered.count(),
        "total": float(agg["total"] or 0),
        "cash": float(cash),
        "card": float(card),
        "tips": float(agg["tips"] or 0),
        "fees": float(agg["fees"] or 0),
        "cashDue": float(due["s"] or 0),
        "cashDueCount": due["n"] or 0,
    }


def courier_history(user, limit=30) -> list:
    """Faqat shu kuryer yetkazgan buyurtmalar: to'lov turi va kassaga topshirilganmi."""
    rows = Order.objects.filter(courier=user, status=Order.Status.DELIVERED).order_by("-updated_at")[:limit]
    return [
        {
            "id": o.pk, "at": _iso(o.updated_at), "total": float(o.total), "tip": float(o.courier_tip),
            "payment": o.payment_method, "paymentLabel": o.get_payment_method_display(),
            "cash": o.is_cash, "handedOver": o.cash_handed_over, "address": o.address_text,
        }
        for o in rows
    ]


def courier_order(o, times) -> dict:
    t = times.get(o.pk, {})
    cash_due = o.payment_method == Order.PaymentMethod.CASH and o.payment_status != Order.PaymentStatus.PAID
    # Ketma-ket qadamlar: 📦 Oldim → 🛵 Yo'ldaman → 📍 Keldim → ✅ Yetkazib berildi
    if o.status == Order.Status.ON_THE_WAY:
        step = "deliver" if o.arrived_at else "arrive"
    elif o.picked_up_at:
        step = "go"
    else:
        step = "pickup"
    branch = o.branch
    return {
        "id": o.pk,
        "status": o.status,
        "statusLabel": o.get_status_display(),
        "step": step,
        # Oshxona hali tayyorlayapti — kuryer baribir "Oldim" bosishi mumkin (oshpaz tugmani bosmay qolsa ham zanjir to'xtamaydi)
        "kitchen": o.status in (Order.Status.ACCEPTED, Order.Status.COOKING),
        "customer": o.customer_name,
        "phone": o.phone,
        "address": o.address_text,
        "details": o.address_details,
        "comment": o.comment,
        "items": _items(o),
        "total": float(o.total),
        "cashDue": cash_due,
        "maps": o.map_links,
        # Navigator: olib ketishdan oldin — filialgacha, keyin — mijozgacha
        "dest": {"lat": float(o.latitude), "lng": float(o.longitude)} if o.latitude is not None else None,
        "branch": {"name": branch.name, "address": branch.address, **branch.coords} if branch else None,
        "scheduledAt": _iso(o.scheduled_at) if o.scheduled_at else None,
        "readyAt": _iso(t.get(Order.Status.READY)),
        "onTheWayAt": _iso(t.get(Order.Status.ON_THE_WAY)),
        "arrivedAt": _iso(o.arrived_at),
        # Qabul qilish: kuryer hali tasdiqlamagan bo'lsa — "Qabul qilaman / Ololmayman" va qolgan vaqt
        "awaitingAccept": telegram.awaiting_accept(o),
        "acceptDeadline": _iso(accept_deadline(o)) if telegram.awaiting_accept(o) else None,
        "needsCode": delivery_code_required(o),
    }


def courier_gps(user) -> dict:
    loc = CourierLocation.objects.filter(courier_id=user.pk).first()
    return loc.to_public() if loc else {"fresh": False}


def courier_payload(user) -> dict:
    orders = list(
        Order.objects.filter(courier=user, status__in=(Order.Status.ACCEPTED, Order.Status.COOKING, Order.Status.READY, Order.Status.ON_THE_WAY))
        .select_related("branch").prefetch_related("items").order_by("created_at")
    )
    times = _status_times(orders)
    branch = Branch.objects.filter(pk=user.branch_id).first() if user.branch_id else None
    return {
        "ok": True,
        "online": user.is_online,
        "gps": courier_gps(user),
        "branch": {"id": branch.pk, "name": branch.name, "address": branch.address, **branch.coords} if branch else None,
        "orders": [courier_order(o, times) for o in orders],
        "report": courier_report(user),
        "history": courier_history(user),
    }


@require_GET
@role_required(User.Role.COURIER)
def courier_feed(request):
    request.user.refresh_from_db(fields=["is_online"])
    return JsonResponse(courier_payload(request.user))


@require_POST
@role_required(User.Role.COURIER)
def courier_location(request):
    """Kuryer paneli GPS koordinatasini yuboradi (watchPosition, ~10 soniyada bir). Javob: GPS holati."""
    data = _body(request)
    try:
        lat, lng = Decimal(str(data.get("lat"))), Decimal(str(data.get("lng")))
        if not (lat.is_finite() and lng.is_finite() and -90 <= lat <= 90 and -180 <= lng <= 180):
            raise InvalidOperation
    except (InvalidOperation, TypeError, ValueError):
        return _err(_("Invalid coordinates."))
    try:
        accuracy = max(0, int(float(data.get("accuracy") or 0)))
    except (TypeError, ValueError):
        accuracy = None
    if accuracy and accuracy > GPS_ACCURACY_LIMIT_M:
        return _err(_("GPS signal is too weak. Go outside or turn on high-accuracy location."))

    def _num(key, cast):
        try:
            value = cast(float(data.get(key)))
            return value if value == value else None  # NaN
        except (TypeError, ValueError):
            return None

    speed = _num("speed", lambda v: Decimal(str(round(v, 2))))
    save_courier_location(request.user, lat, lng, accuracy=accuracy, heading=_num("heading", int), speed=speed)
    return JsonResponse({"ok": True, "gps": courier_gps(request.user)})


_KEEP = object()


def save_courier_location(user, lat, lng, *, accuracy=None, heading=None, speed=None, live_until=_KEEP) -> None:
    """
    Kuryer koordinatasi (panel GPS'i va Telegram'dagi lokatsiya / jonli lokatsiya uchun umumiy).
    live_until — Telegram jonli lokatsiyasi tugash vaqti (oddiy lokatsiya — None; panel GPS'i — o'zgarmaydi).
    """
    lat, lng = Decimal(str(lat)), Decimal(str(lng))
    from apps.branches.services import assign_since

    previous = CourierLocation.objects.filter(courier_id=user.pk).values_list("updated_at", flat=True).first()
    if speed is not None:
        speed = Decimal(str(speed))
        speed = speed if speed.is_finite() and abs(speed) < 1000 else None
    defaults = {
        "latitude": lat.quantize(Decimal("0.000001")), "longitude": lng.quantize(Decimal("0.000001")),
        "accuracy": accuracy, "heading": heading, "speed": speed, "updated_at": timezone.now(),
    }
    if live_until is not _KEEP:
        defaults["live_until"] = live_until
    CourierLocation.objects.update_or_create(courier_id=user.pk, defaults=defaults)
    # GPS eskirib qolgan Online kuryer yana "bo'sh" bo'ldi — kutib turgan buyurtmalar darhol unga taqsimlanadi
    if user.is_online and user.branch_id and (previous is None or previous < assign_since()):
        assign_waiting(user.branch_id)


def set_courier_online(user, online: bool, *, reason=None) -> str | None:
    """
    Online / Offline (panel va bot uchun umumiy). Xato bo'lsa — matn.
    Online → smena ochiladi; Offline → smena yopilib natijasi kuryer tarixiga yoziladi (apps/branches/shifts.py).
    reason: kim tugatdi (CourierShift.EndReason) — standart: kuryer o'zi.
    """
    from apps.branches import shifts
    from apps.branches.models import CourierShift

    if online:
        # Majburiy GPS: joylashuv yoqilmagan (yoki eskirgan) kuryer Online bo'la olmaydi va unga buyurtma tushmaydi
        if not courier_gps(user).get("fresh"):
            return _("Turn on location (GPS) first — without it you cannot start work.")
        if not user.branch_id:
            return _("You are not assigned to a branch. Ask your manager.")
    now = timezone.now()
    if online:
        shifts.open_shift(user, now)
    else:
        shifts.close_shift(user, reason or CourierShift.EndReason.SELF, now)
    user.is_online = online
    user.online_changed_at = now
    user.save(update_fields=["is_online", "online_changed_at"])
    if online:
        assign_waiting(user.branch_id)
    return None


def delivery_code_required(order) -> bool:
    from django.conf import settings

    return bool(getattr(settings, "DELIVERY_CODE_REQUIRED", True) and order.delivery_code)


def check_delivery_code(user, order, code) -> str | None:
    """Mijoz aytgan 4 xonali kod. DELIVERY_CODE_MAX_ATTEMPTS marta xato — bloklanadi, menejer yopadi."""
    from django.conf import settings

    limit = getattr(settings, "DELIVERY_CODE_MAX_ATTEMPTS", 5)
    if order.delivery_code_attempts >= limit:
        return _("Too many wrong codes. Ask the manager to close order #%(id)s.") % {"id": order.pk}
    code = "".join(ch for ch in str(code or "") if ch.isdigit())
    if not code:
        return _("Ask the customer for the 4-digit delivery code and enter it.")
    if code == order.delivery_code:
        return None
    Order.objects.filter(pk=order.pk).update(delivery_code_attempts=F("delivery_code_attempts") + 1)
    order.delivery_code_attempts += 1
    left = limit - order.delivery_code_attempts
    log_action(AuditLog.Action.UPDATE, order, changes={"delivery_code": ["", "noto'g'ri kod"]}, actor=user)
    if left <= 0:
        telegram.notify_branch_staff(
            order.branch_id, f"⚠️ Kuryer {user.display_name} buyurtma <b>#{order.pk}</b> uchun yetkazish kodini "
            f"{limit} marta xato kiritdi. Mijoz bilan bog'lanib, buyurtmani paneldan yoping.")
        return _("Too many wrong codes. Ask the manager to close order #%(id)s.") % {"id": order.pk}
    return _("Wrong code. Attempts left: %(n)s.") % {"n": left}


def check_courier_distance(user, order, action) -> None:
    """
    "Keldim" / "Yetkazildi" bosilganda kuryer mijoz manzilidan DELIVERY_MAX_DISTANCE_M dan uzoq bo'lsa — bloklamaydi,
    lekin Audit Log'ga yoziladi va menejerga xabar boradi (GPS xatosi bo'lishi mumkin).
    """
    from django.conf import settings

    from apps.core.geo import haversine_km

    if order.latitude is None:
        return
    loc = CourierLocation.objects.filter(courier_id=user.pk).first()
    if loc is None or not loc.is_fresh:
        return
    meters = int(haversine_km(loc.latitude, loc.longitude, order.latitude, order.longitude) * 1000)
    limit = getattr(settings, "DELIVERY_MAX_DISTANCE_M", 300)
    if meters <= limit + (loc.accuracy or 0):
        return
    label = {"arrived": "«Keldim»", "delivered": "«Yetkazib berildi»"}[action]
    log_action(AuditLog.Action.UPDATE, order, changes={"courier_distance_m": ["", meters]}, actor=user,
               note=f"{label} manzildan {meters} m uzoqda bosildi")
    telegram.notify_branch_staff(
        order.branch_id, f"📍 Kuryer {user.display_name} buyurtma <b>#{order.pk}</b> uchun {label} ni "
        f"mijoz manzilidan <b>{meters} m</b> uzoqda bosdi. Tekshirib ko'ring.")


def perform_courier_step(user, order, action, tip=None, code=None) -> str | None:
    """
    Kuryer qadami (panel va Telegram bot uchun umumiy): accept / decline, picked → go → arrived → delivered.
    Xato bo'lsa — matn, muvaffaqiyatli bo'lsa — None.
    "delivered" — mijozdan olingan yetkazish kodi (code) bilan; kuryer manzildan uzoq bo'lsa — menejerga ogohlantirish.
    """
    if action == "accept":
        return courier_accept(order, user)
    if action == "decline":
        return courier_decline(order, user)
    if action == "delivered" and order.status == Order.Status.ON_THE_WAY and delivery_code_required(order):
        error = check_delivery_code(user, order, code)
        if error:
            return error
    if order.courier_assigned_at and not order.courier_accepted_at:
        # Qadam bosildi — demak kuryer buyurtmani oldi (alohida "Qabul qilaman" shart emas)
        order.courier_accepted_at = timezone.now()
        order.save(update_fields=["courier_accepted_at", "updated_at"])
    before_dispatch = (Order.Status.ACCEPTED, Order.Status.COOKING, Order.Status.READY)
    if action == "picked" and order.status in before_dispatch and not order.picked_up_at:
        # 📦 Oldim — mijozga "kuryer buyurtmani oldi" + kuryerning telefoni
        order.picked_up_at = timezone.now()
        order.save(update_fields=["picked_up_at", "updated_at"])
        log_action(AuditLog.Action.UPDATE, order, changes={"picked_up_at": ["", "olib ketdi"]}, actor=user)
        if order.status == Order.Status.READY:
            telegram.notify_customer_progress(order.pk)
        else:
            # Oshxona "Tayyor" bosmagan bo'lsa ham: kuryer oldi → tayyor (xabar set_status orqali bitta boradi)
            order.set_status(Order.Status.READY, changed_by=user, note=_("Courier picked up"))
    elif action == "go" and order.status in before_dispatch:
        # 🛵 Yo'ldaman
        if not order.picked_up_at:
            order.picked_up_at = timezone.now()
            order.save(update_fields=["picked_up_at", "updated_at"])
        order.set_status(Order.Status.ON_THE_WAY, changed_by=user, note=_("Courier"))
    elif action == "arrived" and order.status == Order.Status.ON_THE_WAY and not order.arrived_at:
        # 📍 Keldim
        order.arrived_at = timezone.now()
        order.save(update_fields=["arrived_at", "updated_at"])
        log_action(AuditLog.Action.UPDATE, order, changes={"arrived_at": ["", "manzilga keldi"]}, actor=user)
        telegram.notify_customer_progress(order.pk)
    elif action == "delivered" and order.status == Order.Status.ON_THE_WAY:
        # ✅ Yetkazib berildi — buyurtmani faqat kuryer yopadi. Naqd bo'lsa — summa kuryerning
        # "Yig'ilgan buyurtma puli (kassaga topshiriladigan)" hisobiga tushadi (cash_handed_over=False).
        try:
            tip = Decimal(str(tip or 0))
        except InvalidOperation:
            tip = Decimal(0)
        if tip.is_finite() and Decimal(0) < tip <= Decimal(10_000_000):  # "NaN" bilan taqqoslash InvalidOperation beradi
            order.courier_tip = tip
            order.save(update_fields=["courier_tip", "updated_at"])
        order.set_status(Order.Status.DELIVERED, changed_by=user, note=_("Courier"))
    else:
        return _("Order #%(id)s: this action is no longer available.") % {"id": order.pk}
    if action in ("arrived", "delivered"):
        check_courier_distance(user, order, action)
    if action in ("picked", "arrived"):
        from .realtime import order_event

        order_event(order, action)  # holat o'zgarmagan qadamlar (Oldim / Keldim) — panellarga alohida hodisa
    return None


def staff_cancel_order(user, order, reason) -> str | None:
    """
    Kuryer yoki menejer buyurtmani bekor qiladi — sababi majburiy (3–200 belgi). Sabab holatlar tarixiga yoziladi,
    filial xodimlariga Telegram xabar boradi; bonus/promo qaytarish va mijozga xabar — set_status ichida.
    Xato bo'lsa — matn, muvaffaqiyatli bo'lsa — None.
    """
    reason = " ".join(str(reason or "").split())[:200]
    if len(reason) < 3:
        return _("Please write the reason for cancellation.")
    if not order.is_active:
        return _("Order #%(id)s is already closed.") % {"id": order.pk}
    who = _("Courier") if user.role == User.Role.COURIER else _("Manager")
    if not order.set_status(Order.Status.CANCELLED, changed_by=user, note=f"{who} {user.display_name}: {reason}"):
        return _("Order #%(id)s: this action is no longer available.") % {"id": order.pk}
    telegram.notify_branch_staff(
        order.branch_id, f"❌ Buyurtma <b>#{order.pk}</b> bekor qilindi — {who.lower()} {user.display_name}. Sabab: {reason}")
    return None


@require_POST
@role_required(User.Role.COURIER)
def courier_action(request):
    user, data = request.user, _body(request)
    action = data.get("action")
    if action in ("online", "offline"):
        error = set_courier_online(user, action == "online")
        if error:
            return _err(error, 409)
        return JsonResponse({**courier_payload(user), "message": _("You are online — new orders will come to you.") if user.is_online else _("You are offline — no new orders will be assigned.")})

    order = Order.objects.filter(pk=_int_id(data.get("order")), courier=user).first()
    if order is None:
        return _err(_("Order not found."), 404)
    if action == "cancel":
        error = staff_cancel_order(user, order, data.get("reason"))
        if error:
            return _err(error, 409)
        return JsonResponse({**courier_payload(user), "message": _("Order #%(id)s cancelled.") % {"id": order.pk}})
    error = perform_courier_step(user, order, action, data.get("tip"), code=data.get("code"))
    if error:
        return _err(error, 409)
    if action == "decline":
        return JsonResponse({**courier_payload(user), "message": _("Order #%(id)s was passed to another courier.") % {"id": order.pk}})
    return JsonResponse({**courier_payload(user), "message": _("Order #%(id)s: %(status)s") % {"id": order.pk, "status": order.get_status_display()}})


# ================================================================ Menejer

class ManagerPanelView(RoleRequiredMixin, TemplateView):
    allowed_roles = MANAGER_ROLES
    template_name = "dashboard/manager_panel.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        branch = branch_for(self.request)
        ctx.update(
            panel="manager_home", role_label=self.request.user.get_role_display(), branch=branch,
            branches=Branch.objects.all() if self.request.user.is_super_admin else None,
            manager_data=manager_payload(branch, self.request.user),
        )
        return ctx


def manager_payload(branch=None, user=None) -> dict:
    """
    Menejer: FAQAT o'z filialining buyurtmalari va kuryerlari (xaritada ham). Super Admin: tanlangan filial
    (tanlanmagan bo'lsa — hammasi). Filialga biriktirilmagan menejer hech narsa ko'rmaydi.
    """
    site = SiteSettings.load()
    orders_qs = Order.objects.all()
    couriers_qs = User.objects.filter(role=User.Role.COURIER, is_active=True)
    if branch is not None:
        orders_qs = orders_qs.filter(branch=branch)
        couriers_qs = couriers_qs.filter(branch_id=branch.pk)
    elif user is not None and not user.is_super_admin:
        orders_qs, couriers_qs = orders_qs.none(), couriers_qs.none()
    active = list(
        orders_qs.filter(status__in=(Order.Status.ACCEPTED, Order.Status.COOKING, Order.Status.READY, Order.Status.ON_THE_WAY))
        .select_related("branch", "user").prefetch_related("courier").order_by("created_at")
    )
    awaiting = list(orders_qs.filter(status=Order.Status.PENDING_PAYMENT).order_by("created_at")[:30])
    on_route = {}
    for o in active:
        if o.courier_id:
            on_route.setdefault(o.courier_id, []).append(o)
    couriers = []
    delivered_today = dict(
        orders_qs.filter(status=Order.Status.DELIVERED, updated_at__gte=_day_start(), courier__isnull=False)
        .values("courier").annotate(n=Count("id")).values_list("courier", "n")
    )
    cash_due = dict(
        orders_qs.filter(status=Order.Status.DELIVERED, payment_method=Order.PaymentMethod.CASH, cash_handed_over=False, courier__isnull=False)
        .values("courier").annotate(s=Sum("total")).values_list("courier", "s")
    )
    courier_list = list(couriers_qs.order_by("-is_online", "first_name"))
    locations = courier_locations(c.pk for c in courier_list)
    fresh_since = CourierLocation.fresh_since()
    for c in courier_list:
        mine = on_route.get(c.pk, [])
        busy = any(o.status == Order.Status.ON_THE_WAY for o in mine)
        loc = locations.get(c.pk)
        gps_on = bool(loc and loc.updated_at >= fresh_since)
        state = "offline" if not c.is_online else ("busy" if busy else "free")
        couriers.append({
            "id": c.pk, "name": c.display_name, "phone": c.phone or "", "state": state, "online": c.is_online,
            "orders": [o.pk for o in mine], "telegram": bool(c.courier_tg_id),
            "delivered": delivered_today.get(c.pk, 0), "branch": c.branch_id,
            "gps": gps_on, "lat": float(loc.latitude) if loc else None, "lng": float(loc.longitude) if loc else None,
            "seenAt": _iso(loc.updated_at) if loc else None,
            "shiftStart": _iso(c.online_changed_at) if c.is_online and c.online_changed_at else None,
            "cashDue": float(cash_due.get(c.pk) or 0),
        })
    hh_active = HappyHour.for_branch(branch).count()
    return {
        "ok": True,
        "branch": {"id": branch.pk, "name": branch.name, **branch.coords} if branch else None,
        "overdueMinutes": Order.OVERDUE_MINUTES,  # shundan oshgan buyurtma — qizil
        "couriers": couriers,
        "orders": [
            {"id": o.pk, "status": o.status, "statusLabel": o.get_status_display(), "type": o.delivery_type,
             "typeLabel": o.get_delivery_type_display(), "customer": o.customer_name, "address": o.address_text,
             "total": float(o.total), "courier": o.courier_id, "courierName": o.courier.display_name if o.courier_id and o.courier else None,
             "phone": o.phone, "pickedUp": bool(o.picked_up_at), "arrived": bool(o.arrived_at),
             # Raqam Telegram yoki kod bilan tasdiqlanmagan — menejer qabul qilishdan oldin qo'ng'iroq qilib tekshiradi
             "phoneUnverified": not (o.user_id and o.user.phone_verified_at and o.user.phone == o.phone),
             "payment": o.payment_method, "paymentLabel": o.get_payment_method_display(),
             "branchName": o.branch.name if o.branch_id else "",
             "lat": float(o.latitude) if o.latitude is not None else None,
             "lng": float(o.longitude) if o.longitude is not None else None,
             "createdAt": _iso(o.created_at)}
            for o in active
        ],
        "awaitingPayment": [
            {"id": o.pk, "customer": o.customer_name, "phone": o.phone, "total": float(o.total),
             "payment": o.payment_method, "paymentLabel": o.get_payment_method_display(),
             "claimed": bool(o.payment_claimed_at), "createdAt": _iso(o.created_at)}
            for o in awaiting
        ],
        "promos": {
            "twoPlusOne": site.promo_2plus1_enabled,
            "happyHours": site.happy_hours_enabled,
            "happyHoursCount": hh_active,
            "happyHourNow": bool(site.happy_hours_enabled and HappyHour.best_for(branch=branch)),
            # Umumiy (butun tarmoq) almashtirgichlar — faqat Super Admin
            "canToggle": bool(user is not None and user.is_super_admin),
        },
    }


@require_GET
@role_required(*MANAGER_ROLES)
def manager_feed(request):
    return JsonResponse(manager_payload(branch_for(request), request.user))


def confirm_payment(order, actor) -> str | None:
    """Karta / Click: kartaga pul tushganini xodim tasdiqlaydi → "To'langan", buyurtma qabul qilinadi (kuryer taqsimlanadi)."""
    if order.status != Order.Status.PENDING_PAYMENT:
        return _("Order #%(id)s is not waiting for payment.") % {"id": order.pk}
    order.payment_status = Order.PaymentStatus.PAID
    order.payment_confirmed_by = actor
    order.save(update_fields=["payment_status", "payment_confirmed_by", "updated_at"])
    log_action(AuditLog.Action.PAYMENT_CONFIRM, order, changes={"payment_status": ["unpaid", "paid"]}, actor=actor,
               note=f"{order.get_payment_method_display()}: {order.total:.0f} so'm")
    order.set_status(Order.Status.ACCEPTED, changed_by=actor, note=_("Payment confirmed"))
    return None


def accept_cash(courier, actor, branch=None) -> tuple[int, Decimal]:
    """Kuryer yig'gan naqd pulni kassaga qabul qilish: (buyurtmalar soni, summa)."""
    qs = Order.objects.filter(
        courier=courier, status=Order.Status.DELIVERED, payment_method=Order.PaymentMethod.CASH, cash_handed_over=False,
    )
    if branch is not None:
        qs = qs.filter(branch=branch)
    ids = list(qs.values_list("pk", flat=True))
    total = qs.aggregate(s=Sum("total"))["s"] or Decimal(0)
    if ids:
        Order.objects.filter(pk__in=ids).update(
            cash_handed_over=True, cash_handed_over_at=timezone.now(), cash_received_by=actor,
        )
        log_action(
            AuditLog.Action.CASH_HANDOVER, courier, actor=actor,
            changes={"cash_due": [f"{total:.0f}", "0"]},
            note=f"{len(ids)} ta buyurtma: #" + ", #".join(map(str, ids[:30])),
        )
    return len(ids), total


@require_POST
@role_required(*MANAGER_ROLES)
def manager_action(request):
    data = _body(request)
    action = data.get("action")
    site = SiteSettings.load()
    branch = branch_for(request)
    if action in ("assign", "confirm_payment", "cancel"):
        order = Order.objects.filter(pk=_int_id(data.get("order"))).first()
        if order is None or not can_access_order(request.user, order):
            return _err(_("Order not found."), 404)
        if action == "cancel":
            error = staff_cancel_order(request.user, order, data.get("reason"))
            if error:
                return _err(error, 409)
            message = _("Order #%(id)s cancelled.") % {"id": order.pk}
        elif action == "confirm_payment":
            error = confirm_payment(order, request.user)
            if error:
                return _err(error, 409)
            message = _("Payment for order #%(id)s confirmed.") % {"id": order.pk}
        else:
            courier = None
            if data.get("courier"):
                courier = User.objects.filter(pk=_int_id(data["courier"]), role=User.Role.COURIER, is_active=True).first()
                if courier is None or (not request.user.is_super_admin and courier.branch_id != request.user.branch_id):
                    return _err(_("Courier not found."), 404)
            error = assign_courier(order, courier, request.user)
            if error:
                return _err(error, 409)
            message = _("Courier updated for order #%(id)s") % {"id": order.pk}
    elif action == "accept_cash":
        courier = User.objects.filter(pk=_int_id(data.get("courier")), role=User.Role.COURIER).first()
        if courier is None or (not request.user.is_super_admin and courier.branch_id != request.user.branch_id):
            return _err(_("Courier not found."), 404)
        n, total = accept_cash(courier, request.user, None if request.user.is_super_admin else branch)
        message = _("Cash accepted from %(name)s: %(sum)s so'm (%(n)s orders).") % {
            "name": courier.display_name, "sum": f"{total:,.0f}".replace(",", " "), "n": n}
    elif action in ("toggle_2plus1", "toggle_happy_hours"):
        # 2+1 va Baxtli soatlar almashtirgichi butun tarmoqqa ta'sir qiladi — faqat Super Admin.
        # Menejer o'z filiali uchun Baxtli soatlarni "Aksiyalar" sahifasida yaratadi / o'chiradi.
        if not request.user.is_super_admin:
            return _err(_("Only the Super Admin can change promotions for all branches."), 403)
        field = "promo_2plus1_enabled" if action == "toggle_2plus1" else "happy_hours_enabled"
        value = not getattr(site, field)
        setattr(site, field, value)
        site.save(update_fields=[field])
        log_action(AuditLog.Action.UPDATE, site, changes={field: [not value, value]}, actor=request.user)
        label = _("Promotion 2+1") if action == "toggle_2plus1" else _("Happy hours")
        message = (_("%(name)s turned on") if value else _("%(name)s turned off")) % {"name": label}
    else:
        return _err(_("Unknown action."))
    return JsonResponse({**manager_payload(branch, request.user), "message": message})


# ================================================================ Ombor (masalliqlar qoldig'i)

class InventoryView(RoleRequiredMixin, TemplateView):
    """
    Filial ombori. Menejer — FAQAT o'z filiali qoldig'i (kirim, inventarizatsiya, "kam qoldi" chegarasi).
    Super Admin — istalgan filial (?branch=) va retseptlar (taomning bir porsiyasiga ketadigan masalliqlar).
    """

    allowed_roles = MANAGER_ROLES
    template_name = "dashboard/inventory.html"

    def _branch(self):
        branch = branch_for(self.request)
        if branch is None and self.request.user.is_super_admin:
            branch = Branch.objects.order_by("pk").first()  # ombor doim bitta filial bo'yicha ko'rsatiladi
        return branch

    def _redirect(self, branch):
        url = reverse("dashboard:inventory")
        return redirect(f"{url}?branch={branch.pk}" if branch is not None and self.request.user.is_super_admin else url)

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        branch = self._branch()
        ingredients = list(Ingredient.objects.prefetch_related("recipe_items__product").order_by("name"))
        stocks = {s.ingredient_id: s for s in IngredientStock.objects.filter(branch=branch)} if branch else {}
        for i in ingredients:
            i.dishes = sorted({r.product.name for r in i.recipe_items.all()})
            i.branch_stock = stocks.get(i.pk)
            i.state = i.branch_stock.state if i.branch_stock else "untracked"
        ctx.update(
            panel="inventory",
            branch=branch,
            branches=Branch.objects.all() if self.request.user.is_super_admin else None,
            all_label=None,
            ingredients=ingredients,
            stopped=Product.objects.filter(branch_stops__branch=branch, branch_stops__manual=False).distinct() if branch else [],
        )
        if self.request.user.is_super_admin:
            ctx["recipe_products"] = list(
                Product.objects.filter(is_active=True).prefetch_related("sizes", "recipe__ingredient", "recipe__size")
                .order_by("category__sort_order", "sort_order", "name")
            )
        return ctx

    def post(self, request, *args, **kwargs):
        branch = self._branch()
        action = request.POST.get("action")
        if action in ("recipe_save", "recipe_delete"):
            return self._recipe(request, action, branch)
        if branch is None:
            messages.error(request, _("You are not assigned to a branch yet — ask the Super Admin."))
            return redirect("dashboard:inventory")
        ingredient = get_object_or_404(Ingredient, pk=_int_id(request.POST.get("id")))
        try:
            value = Decimal(request.POST.get("amount") or "")
            if not value.is_finite():  # "NaN" / "Infinity"
                raise InvalidOperation
        except InvalidOperation:
            messages.error(request, _("Enter a valid amount."))
            return self._redirect(branch)
        old = IngredientStock.objects.filter(branch=branch, ingredient=ingredient).first()
        old_value = str(old.stock) if old else "—"
        if action == "set":
            if value < 0:
                messages.error(request, _("Enter a valid amount."))
                return self._redirect(branch)
            stock, back = inventory.restock(branch, ingredient, set_to=value)
        elif action == "threshold":
            if value < 0:
                messages.error(request, _("Enter a valid amount."))
                return self._redirect(branch)
            stock, back = inventory.restock(branch, ingredient, threshold=value)
        else:
            if value <= 0:
                messages.error(request, _("Enter a valid amount."))
                return self._redirect(branch)
            stock, back = inventory.restock(branch, ingredient, value)
        log_action(AuditLog.Action.UPDATE, stock, changes={
            "low_stock_threshold" if action == "threshold" else "stock":
                [str(old.low_stock_threshold) if (old and action == "threshold") else old_value,
                 str(stock.low_stock_threshold if action == "threshold" else stock.stock)]})
        msg = _("“%(name)s”: %(stock)s %(unit)s in stock.") % {"name": ingredient.name, "stock": f"{stock.stock:g}", "unit": ingredient.get_unit_display()}
        if back:
            msg += " " + _("Back on the menu: %(dishes)s") % {"dishes": ", ".join(p.name for p in back)}
        messages.success(request, msg)
        return self._redirect(branch)

    def _recipe(self, request, action, branch):
        """Retsept qatori (faqat Super Admin): taomning bitta porsiyasiga masalliq miqdori, masalan pomidor 300 g."""
        if not request.user.is_super_admin:
            messages.error(request, _("Only the Super Admin can edit recipes."))
            return self._redirect(branch)
        if action == "recipe_delete":
            row = get_object_or_404(RecipeItem, pk=_int_id(request.POST.get("id")))
            log_action(AuditLog.Action.DELETE, row, object_repr=str(row))
            row.delete()
            messages.success(request, _("Recipe line deleted."))
            return self._redirect(branch)
        product = get_object_or_404(Product, pk=_int_id(request.POST.get("product")))
        ingredient = get_object_or_404(Ingredient, pk=_int_id(request.POST.get("ingredient")))
        size = None
        if request.POST.get("size"):
            size = get_object_or_404(ProductSize, pk=_int_id(request.POST.get("size")), product=product)
        try:
            qty = Decimal(request.POST.get("quantity") or "")
            if not qty.is_finite() or qty <= 0:
                raise InvalidOperation
        except InvalidOperation:
            messages.error(request, _("Enter a valid amount."))
            return self._redirect(branch)
        row, created = RecipeItem.objects.update_or_create(
            product=product, size=size, ingredient=ingredient, defaults={"quantity": qty})
        log_action(AuditLog.Action.CREATE if created else AuditLog.Action.UPDATE, row, changes={"quantity": ["", str(qty)]})
        messages.success(request, _("Recipe saved: %(row)s") % {"row": f"{product.name}{' ' + size.display_name if size else ''} — {ingredient.name} {qty:g} {ingredient.get_unit_display()}"})
        return self._redirect(branch)

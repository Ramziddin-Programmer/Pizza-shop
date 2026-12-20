"""
Filial va kuryer tanlash:
  - nearest_branch(lat, lng)     — mijozning uyiga eng yaqin faol filial;
  - free_couriers(branch)        — filialning Online, GPS yoqilgan (yangi koordinata) va bo'sh kuryerlari,
                                   filial binosiga yaqinligi bo'yicha saralangan;
  - auto_assign(order)           — eng yaqin bo'sh kuryerga avtomatik biriktirish (Menejer keyin qo'lda o'zgartira oladi);
  - assign_waiting(branch_id)    — kuryer bo'shaganda / Online bo'lganda / GPS yangilanganda kutib turganlarni taqsimlash;
  - assign_all_waiting()         — scheduler har daqiqada: barcha filiallarda kutib turganlar;
  - courier_accept / courier_decline — kuryer buyurtmani qabul qiladi yoki rad etadi (keyingi kuryerga o'tadi);
  - expire_unaccepted()          — scheduler: COURIER_ACCEPT_TIMEOUT_MINUTES ichida qabul qilinmaganlar qayta taqsimlanadi;
  - batch_couriers(order)        — bo'sh kuryer yo'q bo'lsa: bir yo'nalishdagi buyurtmani olib ketmagan kuryerga qo'shish;
  - mark_stale_couriers_offline()— scheduler: lokatsiyasi uzoq yangilanmagan kuryerlar Offline (kuryerga xabar boradi).
"""
import logging

from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.translation import gettext as _

from apps.accounts.models import User
from apps.core.geo import haversine_km

from .models import Branch, CourierLocation

logger = logging.getLogger(__name__)


def nearest_branch(lat, lng, branches=None) -> Branch | None:
    branches = list(branches if branches is not None else Branch.objects.active())
    if not branches or lat is None or lng is None:
        return None
    return min(branches, key=lambda b: b.distance_km(lat, lng))


def courier_locations(courier_ids) -> dict:
    return {loc.courier_id: loc for loc in CourierLocation.objects.filter(courier_id__in=list(courier_ids))}


def preorder_lead():
    """Oldindan berilgan buyurtmaga kuryer kelish vaqtidan shuncha oldin biriktiriladi (settings.PREORDER_COURIER_LEAD_MINUTES)."""
    from django.conf import settings

    return timezone.timedelta(minutes=getattr(settings, "PREORDER_COURIER_LEAD_MINUTES", 45))


def due_now_q(now=None) -> Q:
    """Hozir yetkazilishi kerak bo'lgan buyurtmalar: oddiy yoki kelish vaqti yaqinlashgan oldindan buyurtma."""
    now = now or timezone.now()
    return Q(scheduled_at__isnull=True) | Q(scheduled_at__lte=now + preorder_lead())


def is_due_now(order, now=None) -> bool:
    if order.scheduled_at is None:
        return True
    return order.scheduled_at <= (now or timezone.now()) + preorder_lead()


def busy_courier_ids(branch_id=None) -> set:
    """
    Qo'lida yopilmagan yetkazish buyurtmasi bor kuryerlar. Kelish vaqti hali uzoq oldindan buyurtma kuryerni
    band qilmaydi (menejer uni qo'lda erta biriktirgan bo'lsa ham).
    """
    from apps.orders.models import Order

    qs = Order.objects.filter(
        courier__isnull=False, delivery_type=Order.DeliveryType.DELIVERY,
    ).filter(due_now_q()).exclude(status__in=Order.CLOSED_STATUSES)
    if branch_id:
        qs = qs.filter(branch_id=branch_id)
    return set(qs.values_list("courier_id", flat=True))


def assign_since():
    """Avtomatik biriktirish uchun GPS qanchalik eski bo'lishi mumkin (settings.COURIER_ASSIGN_GPS_MAX_AGE_SECONDS)."""
    from django.conf import settings

    return timezone.now() - timezone.timedelta(seconds=settings.COURIER_ASSIGN_GPS_MAX_AGE_SECONDS)


def free_couriers(branch: Branch, exclude=()) -> list[tuple[User, CourierLocation, float]]:
    """
    (kuryer, joylashuv, filialgacha km) — eng yaqini birinchi. Offline / band / GPS i umuman yo'q yoki juda eski
    (COURIER_ASSIGN_GPS_MAX_AGE_SECONDS, standart 15 daqiqa) kuryerlar kirmaydi. exclude — rad etgan kuryerlar.
    """
    couriers = list(User.objects.filter(role=User.Role.COURIER, is_active=True, is_online=True, branch_id=branch.pk)
                    .exclude(pk__in=list(exclude)))
    if not couriers:
        return []
    locations = courier_locations(c.pk for c in couriers)
    busy = busy_courier_ids()
    fresh_since = assign_since()
    out = []
    for c in couriers:
        loc = locations.get(c.pk)
        if c.pk in busy or loc is None or loc.updated_at < fresh_since:
            continue
        out.append((c, loc, haversine_km(loc.latitude, loc.longitude, branch.latitude, branch.longitude)))
    return sorted(out, key=lambda row: row[2])


def _active_deliveries(courier_id):
    from apps.orders.models import Order

    return list(
        Order.objects.filter(courier_id=courier_id, delivery_type=Order.DeliveryType.DELIVERY)
        .filter(due_now_q()).exclude(status__in=Order.CLOSED_STATUSES)
    )


def can_batch(courier_id, order) -> bool:
    """
    Kuryer qo'lidagi buyurtmalarga `order` ni qo'shsa bo'ladimi (bitta yo'nalish): hammasi shu filialdan, hali
    olib ketilmagan, soni COURIER_BATCH_MAX dan kam va manzillari bir-biriga COURIER_BATCH_RADIUS_KM dan yaqin.
    """
    from django.conf import settings

    limit = getattr(settings, "COURIER_BATCH_MAX", 1)
    if limit <= 1 or order.latitude is None:
        return False
    current = [o for o in _active_deliveries(courier_id) if o.pk != order.pk]
    if not current or len(current) >= limit:
        return False
    radius = getattr(settings, "COURIER_BATCH_RADIUS_KM", 1.5)
    return all(
        o.branch_id == order.branch_id and not o.picked_up_at and o.latitude is not None
        and haversine_km(o.latitude, o.longitude, order.latitude, order.longitude) <= radius
        for o in current
    )


def batch_couriers(order, exclude=()) -> list[User]:
    """Bo'sh kuryer yo'q: shu yo'nalishdagi buyurtmani hali olib ketmagan Online kuryerlar (eng yaqin manzil birinchi)."""
    if not order.branch_id or order.latitude is None:
        return []
    couriers = list(
        User.objects.filter(role=User.Role.COURIER, is_active=True, is_online=True, branch_id=order.branch_id)
        .exclude(pk__in=list(exclude))
    )
    fresh_since = assign_since()
    locations = courier_locations(c.pk for c in couriers)
    return [c for c in couriers if (loc := locations.get(c.pk)) is not None and loc.updated_at >= fresh_since and can_batch(c.pk, order)]


def courier_can_take(courier, order) -> bool:
    """Avtomatik biriktirish oldidan (qulf ostida) qayta tekshiruv: kuryer bo'sh yoki shu yo'nalishga qo'shsa bo'ladi."""
    return courier.pk not in busy_courier_ids() or can_batch(courier.pk, order)


def assign_courier(order, courier, actor, *, auto=False) -> str | None:
    """
    Kuryer biriktirish (doska, menejer paneli va avtomatik taqsimlash uchun umumiy). Xato bo'lsa — matn.
    Kuryer buyurtma filialiga tegishli bo'lishi shart (boshqa filial kuryerlari aralashmaydi).

    Poyga holatlaridan himoya: kuryer va buyurtma qatorlari qulflanadi, buyurtma holati bazadan qayta o'qiladi.
      - avtomatik biriktirishda buyurtmaga shu orada (menejer) kuryer qo'yilgan bo'lsa — tegilmaydi;
      - avtomatik biriktirishda kuryer shu orada boshqa buyurtmani olgan bo'lsa — biriktirilmaydi.
    """
    from apps.audit.models import AuditLog
    from apps.audit.services import log_action
    from apps.notifications import telegram
    from apps.orders.models import Order

    if courier is not None:
        if not courier.is_online:
            return _("%(name)s is offline — orders can be assigned only to online couriers.") % {"name": courier.display_name}
        if order.branch_id and courier.branch_id != order.branch_id:
            return _("%(name)s works at another branch.") % {"name": courier.display_name}
    with transaction.atomic():
        if courier is not None:
            # Bitta kuryer uchun biriktirishlar ketma-ket bajariladi (PostgreSQL da qator qulfi)
            list(User.objects.select_for_update().filter(pk=courier.pk).values_list("pk", flat=True))
        fresh = Order.objects.select_for_update().only("status", "courier_id", "declined_couriers").get(pk=order.pk)
        order.status = fresh.status
        if not order.is_active:
            return _("Order #%(id)s is already closed.") % {"id": order.pk}
        old_id = fresh.courier_id
        if auto:
            if old_id:
                order.courier_id = old_id
                return _("Order #%(id)s already has a courier.") % {"id": order.pk}
            if courier is not None and not courier_can_take(courier, order):
                return _("%(name)s is busy with another order.") % {"name": courier.display_name}
            if courier is not None and courier.pk in (fresh.declined_couriers or []):
                return _("%(name)s has declined this order.") % {"name": courier.display_name}
        if old_id == (courier.pk if courier else None):
            order.courier_id = old_id
            return None
        old = User.objects.filter(pk=old_id).first() if old_id else None
        order.courier = courier
        # Yangi kuryer buyurtmani "Qabul qilaman" bilan tasdiqlashi kerak (COURIER_ACCEPT_TIMEOUT_MINUTES)
        order.courier_assigned_at = timezone.now() if courier is not None else None
        order.courier_accepted_at = None
        order.save(update_fields=["courier", "courier_assigned_at", "courier_accepted_at", "updated_at"])
        if old_id:
            # Oldingi kuryerdagi kartochka "boshqa kuryerga o'tdi" ga almashadi (mijoz ma'lumoti chatda qolmaydi)
            telegram.cleanup_courier_messages(order.pk, reason="reassigned")
        log_action(
            AuditLog.Action.UPDATE, order, changes={"courier": [str(old or ""), str(courier or "")]},
            actor=actor, note="Avtomatik: eng yaqin bo'sh kuryer" if auto else "",
        )
        if courier is not None:
            telegram.notify_courier_assigned(order.pk)  # on_commit — tranzaksiyadan keyin
        from apps.dashboard.realtime import order_event

        order_event(order, "courier", old_courier_id=old_id)
    return None


def auto_assign(order) -> User | None:
    """
    Yetkazish buyurtmasi (to'lov kutilmayotgan) uchun filialning eng yaqin bo'sh kuryeri.
    Oldindan buyurtma (scheduled_at) — faqat kelish vaqtiga PREORDER_COURIER_LEAD_MINUTES qolganda.
    """
    from apps.orders.models import Order

    if (
        order.delivery_type != Order.DeliveryType.DELIVERY
        or order.courier_id
        or not order.branch_id
        or order.status in (Order.Status.PENDING_PAYMENT, *Order.CLOSED_STATUSES)
        or not is_due_now(order)  # oldindan buyurtma: kuryer kelish vaqtiga yaqin (scheduler) biriktiriladi
    ):
        return None
    declined = list(order.declined_couriers or [])
    candidates = [row[0] for row in free_couriers(order.branch, exclude=declined)] or batch_couriers(order, exclude=declined)
    if not candidates:
        return None
    courier = candidates[0]
    error = assign_courier(order, courier, None, auto=True)
    if error:
        logger.info("Avtomatik biriktirish #%s: %s", order.pk, error)
        return None
    return courier


def assign_waiting(branch_id) -> int:
    """Filialda kuryersiz kutib turgan yetkazish buyurtmalarini (eskisi birinchi) bo'sh kuryerlarga taqsimlaydi."""
    from apps.orders.models import Order

    if not branch_id:
        return 0
    waiting = list(
        Order.objects.filter(
            branch_id=branch_id, courier__isnull=True, delivery_type=Order.DeliveryType.DELIVERY,
            status__in=(Order.Status.ACCEPTED, Order.Status.COOKING, Order.Status.READY),
        ).filter(due_now_q()).select_related("branch").order_by("created_at")[:10]
    )
    n = 0
    for order in waiting:
        if auto_assign(order) is None:
            break  # bo'sh kuryer qolmadi
        n += 1
    return n


def assign_all_waiting() -> int:
    """Barcha filiallarda kuryersiz kutib turgan yetkazish buyurtmalari (scheduler har daqiqada chaqiradi)."""
    from apps.orders.models import Order

    branch_ids = set(
        Order.objects.filter(
            courier__isnull=True, delivery_type=Order.DeliveryType.DELIVERY, branch__isnull=False,
            status__in=(Order.Status.ACCEPTED, Order.Status.COOKING, Order.Status.READY),
        ).filter(due_now_q()).values_list("branch_id", flat=True)
    )
    return sum(assign_waiting(b) for b in branch_ids)


def mark_stale_couriers_offline() -> int:
    """
    Online kuryer, lokatsiyasi COURIER_STALE_MINUTES dan ko'p yangilanmagan (telefon o'chgan / internet yo'q / ilova
    yopilgan) → Offline: smena yopiladi (sabab — tizim), kuryerga botda xabar boradi. Jonli lokatsiyasi hali amal
    qilayotgan kuryer (turgan joyida Telegram yangilanish yubormasligi mumkin) tegilmaydi.
    """
    from django.conf import settings

    from apps.branches.models import CourierShift
    from apps.dashboard.staff_views import set_courier_online
    from apps.notifications import telegram

    now = timezone.now()
    cutoff = now - timezone.timedelta(minutes=getattr(settings, "COURIER_STALE_MINUTES", 30))
    online = list(User.objects.filter(role=User.Role.COURIER, is_online=True, online_changed_at__lt=cutoff)
                  | User.objects.filter(role=User.Role.COURIER, is_online=True, online_changed_at__isnull=True))
    if not online:
        return 0
    locs = courier_locations(c.pk for c in online)
    n = 0
    for courier in online:
        loc = locs.get(courier.pk)
        if loc is not None and (loc.updated_at >= cutoff or (loc.live_until and loc.live_until > now)):
            continue
        set_courier_online(courier, False, reason=CourierShift.EndReason.SYSTEM)
        telegram.notify_courier_text(courier.pk, "stale_offline")
        n += 1
    return n


# ================================================================ Kuryer buyurtmani qabul qiladi / rad etadi

def accept_deadline(order):
    from django.conf import settings

    if not order.courier_assigned_at or order.courier_accepted_at:
        return None
    return order.courier_assigned_at + timezone.timedelta(minutes=getattr(settings, "COURIER_ACCEPT_TIMEOUT_MINUTES", 3))


def courier_accept(order, courier) -> str | None:
    """✅ Qabul qilaman. Xato bo'lsa — matn."""
    from apps.audit.models import AuditLog
    from apps.audit.services import log_action
    from apps.orders.models import Order

    with transaction.atomic():
        fresh = Order.objects.select_for_update().filter(pk=order.pk).first()
        if fresh is None or fresh.courier_id != courier.pk or not fresh.is_active:
            return _("Order #%(id)s is no longer assigned to you.") % {"id": order.pk}
        if fresh.courier_accepted_at:
            return None
        fresh.courier_accepted_at = timezone.now()
        fresh.save(update_fields=["courier_accepted_at", "updated_at"])
        order.courier_accepted_at = fresh.courier_accepted_at
        log_action(AuditLog.Action.UPDATE, fresh, changes={"courier_accepted_at": ["", "qabul qildi"]}, actor=courier)
        from apps.dashboard.realtime import order_event

        order_event(fresh, "accepted")
    return None


def courier_decline(order, courier, *, timeout=False) -> str | None:
    """
    ❌ Ololmayman (yoki javob bermadi — timeout=True): kuryer buyurtmadan olinadi va qayta tanlanmaydi,
    buyurtma keyingi bo'sh kuryerga o'tadi. Hech kim bo'lmasa — menejerga xabar.
    Olib ketilgan (📦 Oldim) buyurtmani rad etib bo'lmaydi.
    """
    from apps.audit.models import AuditLog
    from apps.audit.services import log_action
    from apps.notifications import telegram
    from apps.orders.models import Order

    with transaction.atomic():
        # of=("self",): PostgreSQL LEFT JOIN (branch bo'sh bo'lishi mumkin) ning nullable tomonini qulflay olmaydi
        fresh = Order.objects.select_for_update(of=("self",)).select_related("branch").filter(pk=order.pk).first()
        if fresh is None or fresh.courier_id != courier.pk or not fresh.is_active:
            return _("Order #%(id)s is no longer assigned to you.") % {"id": order.pk}
        if fresh.picked_up_at or fresh.status == Order.Status.ON_THE_WAY:
            return _("You have already picked up order #%(id)s — it cannot be declined.") % {"id": order.pk}
        if timeout and fresh.courier_accepted_at:
            return None
        fresh.declined_couriers = sorted({*(fresh.declined_couriers or []), courier.pk})
        fresh.courier = None
        fresh.courier_assigned_at = fresh.courier_accepted_at = None
        fresh.save(update_fields=["courier", "declined_couriers", "courier_assigned_at", "courier_accepted_at", "updated_at"])
        telegram.cleanup_courier_messages(fresh.pk, reason="timeout" if timeout else "declined")
        log_action(AuditLog.Action.UPDATE, fresh, changes={"courier": [str(courier), ""]}, actor=None if timeout else courier,
                   note="Kuryer javob bermadi" if timeout else "Kuryer rad etdi")
        from apps.dashboard.realtime import order_event

        order_event(fresh, "courier", old_courier_id=courier.pk)
        nxt = auto_assign(fresh)
        if nxt is None:
            telegram.notify_branch_staff(
                fresh.branch_id,
                f"⚠️ <b>Buyurtma #{fresh.pk}</b> kuryersiz qoldi: {courier.display_name} "
                + ("javob bermadi" if timeout else "rad etdi") + ". Bo'sh kuryer yo'q — qo'lda biriktiring.",
            )
    order.courier_id = fresh.courier_id
    return None


def expire_unaccepted() -> int:
    """Scheduler: COURIER_ACCEPT_TIMEOUT_MINUTES ichida "Qabul qilaman" bosilmagan buyurtmalar keyingi kuryerga o'tadi."""
    from django.conf import settings

    from apps.notifications import telegram
    from apps.orders.models import Order

    limit = timezone.now() - timezone.timedelta(minutes=getattr(settings, "COURIER_ACCEPT_TIMEOUT_MINUTES", 3))
    stale = list(
        Order.objects.filter(courier__isnull=False, courier_accepted_at__isnull=True, courier_assigned_at__lt=limit,
                             picked_up_at__isnull=True)
        .exclude(status__in=(*Order.CLOSED_STATUSES, Order.Status.ON_THE_WAY)).select_related("courier")
    )
    n = 0
    for order in stale:
        courier = order.courier
        if courier_decline(order, courier, timeout=True) is None:
            telegram.notify_courier_text(courier.pk, "accept_timeout", order_id=order.pk)
            n += 1
    return n


def remind_live_location() -> int:
    """Scheduler: jonli lokatsiya tugashiga LIVE_LOCATION_REMIND_MINUTES qolgan Online kuryerlarga eslatma."""
    from django.conf import settings

    from apps.notifications import telegram

    now = timezone.now()
    soon = now + timezone.timedelta(minutes=getattr(settings, "LIVE_LOCATION_REMIND_MINUTES", 10))
    rows = list(
        CourierLocation.objects.filter(live_until__gt=now, live_until__lte=soon, courier__is_online=True)
        .filter(Q(live_reminded_at__isnull=True) | Q(live_reminded_at__lt=now - timezone.timedelta(hours=1)))
    )
    for loc in rows:
        minutes = max(1, int((loc.live_until - now).total_seconds() // 60))
        telegram.notify_courier_text(loc.courier_id, "live_ending", minutes=minutes)
    CourierLocation.objects.filter(pk__in=[r.pk for r in rows]).update(live_reminded_at=now)
    return len(rows)

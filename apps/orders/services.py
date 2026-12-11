"""
Savatcha → narx hisobi → buyurtma. Sayt (va keyinchalik bot) shu funksiyalarni chaqiradi.

Narx HAR DOIM shu yerda, bazadagi narxlar bo'yicha qayta hisoblanadi: brauzer yuborgan summalarga ishonilmaydi.

Hisob tartibi:
    taomlar summasi (subtotal)
  − avtomatik chegirma  (olib ketish % yoki "Baxtli soatlar" % — ikkalasidan eng kattasi)
  − promokod chegirmasi (avtomatik chegirmadan keyingi summaga)
  + yetkazib berish     (masofa → DeliveryTariff; bepul yetkazish chegarasi / promokod)
  − keshbek ballari     (SiteSettings.max_bonus_payment_percent gacha va balansdan oshmaydi)
  = jami
"""
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal, InvalidOperation

from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext as _

from apps.accounts.backends import normalize_phone
from apps.accounts.models import BonusTransaction
from apps.catalog.models import Ingredient, Product, ProductSize
from apps.core.db import atomic_all
from apps.core.geo import road_distance_km
from apps.core.models import SiteSettings

from .loyalty import FREE_PIZZA_SIZE_CM, birthday_active, loyalty_status
from .models import AbandonedCart, DeliveryTariff, DeliveryZone, HappyHour, Order, OrderItem, PromoCode

ZERO = Decimal("0")
MAX_LINES = 30
MAX_QTY = 50
ORDER_TYPES = {c.value for c in Order.DeliveryType}
PAYMENT_METHODS = {c.value for c in Order.PaymentMethod}
# O'zbekiston chegaralari (taxminan) — xaritadan noto'g'ri nuqta kelmasligi uchun
LAT_RANGE, LNG_RANGE = (37.0, 46.0), (55.9, 73.2)
TABLE_BOOKING_DAYS_AHEAD = 7
TABLE_BOOKING_MINUTES = 120  # bitta bron stolni shuncha vaqt band qiladi (oldin/keyin shu oraliqda boshqa bron yo'q)
PREORDER_MIN_MINUTES = 30  # oldindan buyurtma kamida shuncha daqiqadan keyinga


class CheckoutError(Exception):
    """Buyurtma berib bo'lmaydi. `errors` — {maydon: xabar}."""

    def __init__(self, errors: dict):
        super().__init__(errors)
        self.errors = errors


def _dec(value) -> Decimal | None:
    try:
        return Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None


def _as_dict(value) -> dict:
    """Brauzerdan kelgan ichki obyekt: dict bo'lmasa (satr, son, ro'yxat) — bo'sh dict (aks holda .get() → 500)."""
    return value if isinstance(value, dict) else {}


def _round(value: Decimal) -> Decimal:
    return value.quantize(Decimal("1"), rounding=ROUND_HALF_UP)


DOUGH_TYPES = {"classic", "thin"}


@dataclass
class Line:
    product: Product
    size: object
    ingredients: list
    qty: int
    gift: bool = False  # "har 5-buyurtmada bepul pitsa"
    half: Product | None = None  # yarim-yarim: ikkinchi yarmi
    half_size: object = None
    dough: str = ""  # classic | thin (faqat pitsalar)

    @property
    def base_price(self) -> Decimal:
        """Yarim-yarim — ikki yarmidan qimmatrog'ining narxi (Dodo / Papa John's kabi)."""
        if self.gift:
            return ZERO
        if self.half is not None:
            return max(self.size.price, self.half_size.price)
        return self.size.price

    @property
    def unit_price(self) -> Decimal:
        if self.gift:
            return ZERO
        return self.base_price + sum((i.price for i in self.ingredients), ZERO)

    @property
    def display_name(self) -> str:
        return f"{self.product.name} / {self.half.name}"[:100] if self.half is not None else self.product.name

    @property
    def total(self) -> Decimal:
        return self.unit_price * self.qty


@dataclass
class Quote:
    lines: list = field(default_factory=list)
    order_type: str = Order.DeliveryType.DELIVERY
    subtotal: Decimal = ZERO
    auto_discount: Decimal = ZERO
    auto_discount_note: str = ""
    auto_discount_kind: str = ""  # takeaway | happy_hour
    happy_hour: HappyHour | None = None
    promo: PromoCode | None = None
    promo_discount: Decimal = ZERO
    promo_free_delivery: bool = False
    delivery_price: Decimal = ZERO
    distance_km: Decimal | None = None
    delivery_minutes: int | None = None
    bonus_balance: Decimal = ZERO
    bonus_max: Decimal = ZERO
    bonus_used: Decimal = ZERO
    total: Decimal = ZERO
    zone: DeliveryZone | None = None
    branch: object = None  # apps.branches.models.Branch — buyurtma tushadigan filial
    free_delivery_from: Decimal = ZERO
    loyalty: dict | None = None
    gift_line: Line | None = None
    branch_notice: str = ""  # yetkazish: eng yaqin filial yopiq — buyurtma boshqa ochiq filialdan
    suggested_branch: object = None  # olib ketish / stol: tanlangan filial yopiq — tavsiya qilinadigan ochiq filial
    errors: dict = field(default_factory=dict)

    def as_json(self) -> dict:
        f = lambda d: float(d)  # noqa: E731
        return {
            "orderType": self.order_type,
            "subtotal": f(self.subtotal),
            "autoDiscount": f(self.auto_discount),
            "autoDiscountNote": self.auto_discount_note,
            "autoDiscountKind": self.auto_discount_kind,
            "happyHour": self.happy_hour.to_public() if self.happy_hour else None,
            "promo": {"code": self.promo.code, "freeDelivery": self.promo_free_delivery} if self.promo else None,
            "promoDiscount": f(self.promo_discount),
            "deliveryPrice": f(self.delivery_price),
            "distanceKm": f(self.distance_km) if self.distance_km is not None else None,
            "deliveryMinutes": self.delivery_minutes,
            "bonusBalance": f(self.bonus_balance),
            "bonusMax": f(self.bonus_max),
            "bonusUsed": f(self.bonus_used),
            "total": f(self.total),
            "zone": self.zone.name if self.zone else None,
            "branch": {"id": self.branch.pk, "name": self.branch.name, "address": self.branch.address,
                       "lat": float(self.branch.latitude), "lng": float(self.branch.longitude)} if self.branch else None,
            "freeDeliveryFrom": f(self.free_delivery_from),
            "loyalty": self.loyalty,
            "freePizza": {
                "productId": self.gift_line.product.pk,
                "name": self.gift_line.product.name,
                "size": self.gift_line.size.display_name,
                "value": f(self.gift_line.size.price),
            } if self.gift_line else None,
            "branchNotice": self.branch_notice,
            "suggestedBranch": {"id": self.suggested_branch.pk, "name": self.suggested_branch.name,
                                "address": self.suggested_branch.address} if self.suggested_branch else None,
            "errors": self.errors,
        }


# ---------------------------------------------------------------- Savatcha

def parse_lines(raw_items, *, lenient: bool = False) -> list[Line]:
    """
    Brauzer savatchasi → bazadagi taomlar. Stop-listdagi yoki o'chirilgan taom bo'lsa — CheckoutError.
    lenient=True — noto'g'ri / tugagan qator xato bermaydi, faqat o'zi tushib qoladi (savatcha sinxronlash).
    Barcha qatorlar uchun taomlar BITTA so'rov (+ prefetch) bilan olinadi.
    """
    if not isinstance(raw_items, list) or not raw_items:
        if lenient:
            return []
        raise CheckoutError({"items": _("Your cart is empty")})
    if len(raw_items) > MAX_LINES:
        if not lenient:
            raise CheckoutError({"items": _("Too many items in the cart")})
        raw_items = raw_items[:MAX_LINES]

    invalid = _("Cart data is invalid. Please refresh the page.")
    wanted = []
    for raw in raw_items:
        try:
            wanted.append(_parse_raw_line(raw, invalid))
        except CheckoutError:
            if not lenient:
                raise
            wanted.append(None)

    ids = {w[0] for w in wanted if w} | {w[4] for w in wanted if w and w[4]}
    products = {
        p.pk: p
        for p in Product.objects.orderable()
        .filter(pk__in=ids)
        .prefetch_related("sizes", "allowed_ingredients", "combo_items__item__sizes", "combo_items__size")
    } if ids else {}
    lines = []
    for w in wanted:
        if w is None:
            lines.append(None)
            continue
        try:
            lines.append(_build_line(products, *w))
        except CheckoutError:
            if not lenient:
                raise
            lines.append(None)
    return lines if lenient else [line for line in lines if line is not None]


def _parse_raw_line(raw, invalid):
    if not isinstance(raw, dict):
        raise CheckoutError({"items": invalid})
    try:
        pid, sid = int(raw.get("productId")), int(raw.get("sizeId"))
        qty = int(raw.get("qty", 1))
        ing_ids = sorted({int(i) for i in raw.get("ingredientIds") or []})
        half_id = int(raw["halfProductId"]) if raw.get("halfProductId") else None
    except (TypeError, ValueError):
        raise CheckoutError({"items": invalid}) from None
    dough = raw.get("dough") if raw.get("dough") in DOUGH_TYPES else ""
    if not 1 <= qty <= MAX_QTY:
        raise CheckoutError({"items": _("Quantity must be between 1 and 50")})
    return pid, sid, ing_ids, qty, half_id, dough


def _build_line(products, pid, sid, ing_ids, qty, half_id, dough) -> Line:
    gone = _("Some dishes in your cart are no longer available. Please update your cart.")
    product = products.get(pid)
    if product is None or not combo_available(product):
        raise CheckoutError({"items": gone})
    size = next((s for s in product.sizes.all() if s.pk == sid), None)
    allowed = {i.pk: i for i in product.allowed_ingredients.all() if i.is_available}
    if size is None or any(i not in allowed for i in ing_ids):
        raise CheckoutError({"items": gone})
    line = Line(product, size, [allowed[i] for i in ing_ids], qty, dough=dough if size.size_cm else "")
    if half_id:
        half = products.get(half_id)
        half_size = next((s for s in half.sizes.all() if s.size_cm == size.size_cm), None) if half else None
        if half is None or half_size is None:
            raise CheckoutError({"items": gone})
        ok = (
            size.size_cm and half_id != pid and not ing_ids
            and product.allow_half and half.allow_half and not product.is_combo and not half.is_combo
        )
        if not ok:
            raise CheckoutError({"items": _("This half-and-half pizza cannot be made. Please update your cart.")})
        line.half, line.half_size = half, half_size
    return line


def combo_available(product) -> bool:
    """Kombo: tarkibidagi biror taom stop-listda bo'lsa — kombo ham buyurtma qilinmaydi."""
    return all(ci.item.is_active and ci.item.is_available for ci in product.combo_items.all())


def _gift_line(product_id) -> Line | None:
    """Bepul pitsa: tanlangan pitsaning o'rtacha (28 sm) varianti, masalliqlarsiz."""
    try:
        pid = int(product_id)
    except (TypeError, ValueError):
        return None
    product = Product.objects.orderable().filter(pk=pid).prefetch_related("sizes").first()
    if product is None:
        return None
    size = next((s for s in product.sizes.all() if s.size_cm == FREE_PIZZA_SIZE_CM), None)
    return Line(product, size, [], 1, gift=True) if size else None


# ---------------------------------------------------------------- Narx

def _location(data):
    loc = _as_dict(data.get("location"))
    lat, lng = _dec(loc.get("lat")), _dec(loc.get("lng"))
    if lat is None or lng is None:
        return None
    if not (LAT_RANGE[0] <= lat <= LAT_RANGE[1] and LNG_RANGE[0] <= lng <= LNG_RANGE[1]):
        return None
    return lat.quantize(Decimal("0.000001")), lng.quantize(Decimal("0.000001"))


def two_plus_one_discount(lines) -> Decimal:
    """2+1: har 3 ta pitsadan (o'lchamli taom, sovg'a emas) eng arzoni bepul. Qo'shimcha masalliqlar pullik qoladi."""
    prices = sorted(
        (line.base_price for line in lines if not line.gift and getattr(line.size, "size_cm", None) for _i in range(line.qty)),
        reverse=True,
    )
    return sum(prices[2::3], ZERO)  # saralangan ro'yxatda har 3-chi (eng arzonlari)


def build_quote(data: dict, user=None, *, at: datetime | None = None, site: SiteSettings | None = None) -> Quote:
    """
    Narx hisobi. Savatcha noto'g'ri bo'lsa CheckoutError, qolgan muammolar (manzil yo'q, promokod xato)
    `quote.errors` ga yoziladi — savatchada ko'rsatish uchun.
    """
    site = site or SiteSettings.load()
    order_type = data.get("orderType") if data.get("orderType") in ORDER_TYPES else Order.DeliveryType.DELIVERY
    q = Quote(order_type=order_type)
    q.lines = parse_lines(data.get("items"))
    q.loyalty = loyalty_status(user, site)
    gift = data.get("freePizza")
    if isinstance(gift, dict) and gift.get("productId"):
        if not q.loyalty or not q.loyalty["available"]:
            q.errors["freePizza"] = _("The free pizza is not available yet.")
        else:
            line = _gift_line(gift.get("productId"))
            if line is None:
                q.errors["freePizza"] = _("This pizza cannot be chosen as a gift.")
            else:
                q.gift_line = line
                q.lines.append(line)
    q.subtotal = sum((line.total for line in q.lines), ZERO)

    if site.min_order_amount and q.subtotal < site.min_order_amount:
        q.errors["items"] = _("Minimum order amount is %(amount)s so'm") % {"amount": f"{site.min_order_amount:,.0f}".replace(",", " ")}

    # 0) Filial. Yetkazishda — mijozning uyiga eng yaqin faol filial (avtomatik; yopiq bo'lsa — eng yaqin ochig'i);
    #    olib ketish / stol — mijoz tanlagan filial. Filial yo'q (eski o'rnatma) — Sayt sozlamalaridagi oshxona.
    #    Chegirmalardan OLDIN: Baxtli soatlar filialga bog'liq bo'lishi mumkin.
    from apps.branches.models import Branch

    when = _requested_time(data, order_type, at or timezone.now())
    if order_type == Order.DeliveryType.DELIVERY:
        q.branch = Branch.objects.active().first()
        point = _location(data)
        if point is not None:
            from apps.branches.services import nearest_branch

            nearest = nearest_branch(*point)
            if nearest is not None and not nearest.is_open(when):
                # Eng yaqin filial yopiq — eng yaqin OCHIQ filialdan yetkaziladi (mijozga aytiladi)
                alternative = nearest_branch(*point, branches=[b for b in Branch.objects.active() if b.is_open(when)])
                if alternative is not None:
                    q.branch_notice = _("The nearest branch “%(closed)s” is closed at that time (working hours: %(hours)s). "
                                        "Your order will be delivered from the open branch “%(open)s”.") % {
                        "closed": nearest.name, "hours": nearest.working_hours_display, "open": alternative.name}
                    nearest = alternative
            q.branch = nearest or q.branch
    else:
        q.branch, error = _requested_branch(data)
        if error:
            q.errors["branch"] = error
        elif q.branch is not None and not q.branch.is_open(when):
            # Tanlangan filial yopiq — mijozga aytiladi va eng yaqin ochiq filial tavsiya qilinadi
            q.suggested_branch = open_alternative(q.branch, when)
            msg = _("Branch “%(name)s” is closed at that time (working hours: %(hours)s).") % {
                "name": q.branch.name, "hours": q.branch.working_hours_display}
            if q.suggested_branch is not None:
                msg += " " + _("The branch “%(name)s” (%(address)s) is open — choose it.") % {
                    "name": q.suggested_branch.name, "address": q.suggested_branch.address}
            q.errors["branch"] = msg

    # Filial omborida masalliq yetadimi / taom filial stop-listida emasmi
    if q.branch is not None and "items" not in q.errors:
        from apps.catalog.inventory import checkout_problem

        problem = checkout_problem(q.branch, q.lines)
        if problem:
            q.errors["items"] = problem

    # 1) Avtomatik chegirma: olib ketish, Baxtli soatlar, tug'ilgan kun yoki 2+1 — summasi eng kattasi
    candidates = []  # (summa, tur, izoh, happy_hour)

    def percent_of(p):
        return _round(q.subtotal * p / 100)

    if order_type == Order.DeliveryType.PICKUP and site.takeaway_discount_percent:
        p = site.takeaway_discount_percent
        candidates.append((percent_of(p), "takeaway", _("Takeaway discount −%(p)s%%") % {"p": p}, None))
    hh = HappyHour.best_for(order_type, at=at, branch=q.branch) if site.happy_hours_enabled else None
    if hh:
        candidates.append((percent_of(hh.discount_percent), "happy_hour", _("Happy hours: %(title)s −%(p)s%%") % {"title": hh.title, "p": hh.discount_percent}, hh))
    if birthday_active(user, site, timezone.localdate(at) if at else None):
        p = site.birthday_discount_percent
        candidates.append((percent_of(p), "birthday", _("Happy birthday! −%(p)s%%") % {"p": p}, None))
    if site.promo_2plus1_enabled:
        free = two_plus_one_discount(q.lines)
        if free:
            candidates.append((free, "2plus1", _("Promotion 2+1: every 3rd pizza is free"), None))
    if candidates:
        amount, kind, note, q.happy_hour = max(candidates, key=lambda c: c[0])
        q.auto_discount = min(amount, q.subtotal)
        q.auto_discount_kind, q.auto_discount_note = kind, note
    base = q.subtotal - q.auto_discount

    # 2) Promokod
    code = (data.get("promoCode") or "").strip().upper()
    if code:
        promo = PromoCode.objects.filter(code=code).first()
        error = _("Promo code not found") if promo is None else promo.validate_for(user, base)
        if error:
            q.errors["promoCode"] = error
        else:
            q.promo = promo
            q.promo_discount = promo.calculate_discount(base)
            q.promo_free_delivery = promo.discount_type == PromoCode.DiscountType.FREE_DELIVERY
    after_discounts = base - q.promo_discount

    # 3) Yetkazib berish narxi — tanlangan filialdan masofa / hudud bo'yicha
    if order_type == Order.DeliveryType.DELIVERY:
        point = _location(data)
        if point is None:
            q.errors["location"] = _("Choose the delivery location on the map")
        else:
            origin = (q.branch.latitude, q.branch.longitude) if q.branch else (site.restaurant_lat, site.restaurant_lng)
            q.distance_km = road_distance_km(*origin, *point)
            zones = list(DeliveryZone.objects.filter(is_active=True))
            tariff = None if zones else DeliveryTariff.for_distance(q.distance_km)
            if zones:
                # Zonalar sozlangan: narx hududga qarab, zonadan tashqariga yetkazilmaydi
                q.zone = next((z for z in zones if z.contains(*point)), None)
                if q.zone is None:
                    q.errors["location"] = _("Sorry, this address is outside our delivery zones. Choose another address or takeaway.")
                else:
                    q.delivery_minutes = q.zone.estimated_minutes
                    q.free_delivery_from = q.zone.free_from if q.zone.free_from is not None else site.free_delivery_from
                    free = q.promo_free_delivery or (q.free_delivery_from and after_discounts >= q.free_delivery_from)
                    q.delivery_price = ZERO if free else q.zone.price
            elif q.distance_km > site.max_delivery_distance_km or tariff is None:
                q.errors["location"] = _("Sorry, we do not deliver this far (%(km)s km). Choose a closer address or takeaway.") % {"km": q.distance_km}
            else:
                q.delivery_minutes = tariff.estimated_minutes
                q.free_delivery_from = site.free_delivery_from
                free = q.promo_free_delivery or (site.free_delivery_from and after_discounts >= site.free_delivery_from)
                q.delivery_price = ZERO if free else tariff.price

    # 4) Keshbek ballari
    payable = after_discounts + q.delivery_price
    if user is not None and user.is_authenticated:
        q.bonus_balance = Decimal(user.bonus_balance)
        limit = payable * Decimal(site.max_bonus_payment_percent) / 100
        q.bonus_max = max(min(q.bonus_balance, limit), ZERO).quantize(Decimal("1"), rounding=ROUND_DOWN)
        if data.get("useBonus"):
            q.bonus_used = q.bonus_max

    q.total = max(payable - q.bonus_used, ZERO)
    return q


def _requested_branch(data):
    """
    Mijoz tanlagan filial (olib ketish / stol) → (filial, xato). Filial yuborilmagan bo'lsa — birinchi faol filial.
    Yuborilgan filial topilmasa yoki faol bo'lmasa — xato (buyurtma jimgina boshqa filialga ketib qolmaydi).
    """
    from apps.branches.models import Branch

    active = Branch.objects.active()
    raw = data.get("branchId")
    if raw in (None, ""):
        return active.first(), None
    try:
        pk = int(raw)
    except (TypeError, ValueError):
        pk = None
    branch = active.filter(pk=pk).first() if pk else None
    if branch is None:
        return None, _("The selected branch is not available. Please choose another branch.")
    return branch, None


def open_alternative(branch, when):
    """`branch` yopiq bo'lsa — unga eng yaqin, `when` vaqtida ochiq boshqa faol filial (yoki None)."""
    from apps.branches.models import Branch

    others = [b for b in Branch.objects.active().exclude(pk=branch.pk) if b.is_open(when)]
    if not others:
        return None
    return min(others, key=lambda b: b.distance_km(branch.latitude, branch.longitude))


def _requested_time(data: dict, order_type: str, now: datetime) -> datetime:
    """Buyurtma qaysi vaqt uchun: stol — kelish vaqti, oldindan buyurtma — scheduledAt, aks holda hozir."""
    if order_type == Order.DeliveryType.TABLE:
        raw = _as_dict(data.get("table")).get("time")
    else:
        raw = data.get("scheduledAt")
    return (_scheduled_at(raw, now) if raw else None) or now


# ---------------------------------------------------------------- Buyurtma

def _scheduled_at(raw: str, now: datetime) -> datetime | None:
    """'19:30' (bugun, o'tib ketgan bo'lsa ertaga) yoki '2026-12-03T19:30'."""
    raw = raw.strip() if isinstance(raw, str) else ""
    tz = timezone.get_current_timezone()
    try:
        if "T" in raw:
            dt = datetime.fromisoformat(raw)
            return timezone.make_aware(dt, tz) if timezone.is_naive(dt) else dt
        hh, mm = (int(x) for x in raw.split(":"))
        local = timezone.localtime(now)
        dt = local.replace(hour=hh, minute=mm, second=0, microsecond=0)
        return dt + timedelta(days=1) if dt < local else dt
    except (TypeError, ValueError):
        return None


def validate_customer(data: dict, quote: Quote, user, site: SiteSettings, now: datetime) -> dict:
    """Mijoz ma'lumotlari, to'lov turi va (stol band qilishda) vaqt. Xatolar → {maydon: xabar}."""
    errors = dict(quote.errors)
    phone = normalize_phone(data.get("phone") or "")
    if not phone:
        errors["phone"] = _("Use the format +998 90 123 45 67")
    name = (data.get("name") or "").strip()[:100] or (user.display_name if user and user.is_authenticated else "")
    if not name:
        errors["name"] = _("Enter your name")
    if data.get("payment") not in PAYMENT_METHODS:
        errors["payment"] = _("Choose a payment method")

    cleaned = {"phone": phone, "name": name, "payment": data.get("payment"), "scheduled_at": None, "table_number": None, "guests": None}
    if quote.order_type == Order.DeliveryType.TABLE:
        table = _as_dict(data.get("table"))
        try:
            number = int(table.get("number"))
        except (TypeError, ValueError):
            number = 0
        if not 1 <= number <= site.table_count:
            errors["table"] = _("Choose a table")
        try:
            guests = int(table.get("guests") or 2)
        except (TypeError, ValueError):
            guests = 2
        when = _scheduled_at(table.get("time"), now)
        if when is None or when < now - timedelta(minutes=5) or when > now + timedelta(days=TABLE_BOOKING_DAYS_AHEAD):
            errors["tableTime"] = _("Choose your arrival time")
        elif not site.is_open(when):
            errors["tableTime"] = _("We are closed at that time. Working hours: %(hours)s") % {"hours": site.working_hours_display}
        elif "table" not in errors and table_is_booked(quote.branch, number, when):
            errors["table"] = table_booked_message()
        cleaned.update(table_number=number, guests=max(1, min(guests, 30)), scheduled_at=when)
    else:
        raw = data.get("scheduledAt")
        if raw:
            # Oldindan buyurtma (pre-order): ish vaqti ichidagi kelgusi vaqt
            when = _scheduled_at(raw, now)
            if when is None or when < now + timedelta(minutes=PREORDER_MIN_MINUTES - 5) \
                    or when > now + timedelta(days=site.preorder_days_ahead):
                errors["scheduledAt"] = _("Choose a time from %(min)s minutes to %(days)s days ahead") % {
                    "min": PREORDER_MIN_MINUTES, "days": site.preorder_days_ahead}
            elif not site.is_open(when):
                errors["scheduledAt"] = _("We are closed at that time. Working hours: %(hours)s") % {"hours": site.working_hours_display}
            else:
                cleaned["scheduled_at"] = when
        elif not site.is_open(now):
            errors["form"] = _("We are closed now. Choose a time for a pre-order. Working hours: %(hours)s") % {
                "hours": site.working_hours_display}
    branch = quote.branch
    when = cleaned["scheduled_at"] or now
    if branch is not None and "form" not in errors and "branch" not in errors and not branch.is_open(when):
        errors["form"] = _("Branch “%(name)s” is closed at that time. Working hours: %(hours)s") % {
            "name": branch.name, "hours": branch.working_hours_display}
    return {"errors": errors, **cleaned}


def table_booked_message():
    return _("This table is already booked by another guest for that time. Please choose another table or time.")


def table_is_booked(branch, number: int, when: datetime) -> bool:
    """Shu filialda shu stol `when` ± TABLE_BOOKING_MINUTES oralig'ida boshqa (bekor qilinmagan) bron bilan bandmi."""
    window = timedelta(minutes=TABLE_BOOKING_MINUTES)
    qs = Order.objects.filter(
        delivery_type=Order.DeliveryType.TABLE, table_number=number,
        scheduled_at__gt=when - window, scheduled_at__lt=when + window,
    ).exclude(status=Order.Status.CANCELLED)
    qs = qs.filter(branch=branch) if branch is not None else qs.filter(branch__isnull=True)
    return qs.exists()


def place_order(data: dict, user=None, *, now: datetime | None = None, source: str = Order.Source.WEBSITE,
                referral_code: str | None = None) -> Order:
    """Buyurtmani yaratadi. Xato bo'lsa — CheckoutError (hech narsa saqlanmaydi).
    referral_code — ?ref=KOD orqali kelgan yangi mijoz birinchi buyurtmada taklif qilgan do'stiga bog'lanadi."""
    now = now or timezone.now()
    site = SiteSettings.load()
    user = user if user is not None and user.is_authenticated else None
    quote = build_quote(data, user, at=now, site=site)
    c = validate_customer(data, quote, user, site, now)
    if c["errors"]:
        raise CheckoutError(c["errors"])

    loc = _as_dict(data.get("location"))
    point = _location(data) if quote.order_type == Order.DeliveryType.DELIVERY else None
    is_cash = c["payment"] == Order.PaymentMethod.CASH

    # Ikkala baza: buyurtma (default) + mijozning bonus balansi (auth_db)
    with atomic_all():
        if user:
            # Mijoz qatori qulflanadi: bir vaqtda kelgan ikkinchi buyurtma shu yerda kutadi va quyidagi
            # tekshiruvlarni birinchisi saqlangandan keyin qayta o'tadi (bonus, promokod, bepul pitsa ikki marta ishlatilmaydi).
            locked = get_user_model().objects.select_for_update().get(pk=user.pk)  # request.user — SimpleLazyObject
            if quote.bonus_used and locked.bonus_balance < quote.bonus_used:
                raise CheckoutError({"bonus": _("Your cashback balance has changed. Please try again.")})
            if quote.gift_line and not (loyalty_status(user, site) or {}).get("available"):
                raise CheckoutError({"freePizza": _("The free pizza is not available yet.")})
        if quote.branch is not None:
            # Filial qatori qulflanadi: bir vaqtda kelgan buyurtmalar navbat bilan tekshiriladi —
            # bitta stol ikki marta bron qilinmaydi, ombordagi masalliq qoldiqdan ortiq sotilmaydi.
            from apps.branches.models import Branch
            from apps.catalog.inventory import checkout_problem

            list(Branch.objects.select_for_update().filter(pk=quote.branch.pk).values_list("pk", flat=True))
            if quote.order_type == Order.DeliveryType.TABLE and table_is_booked(quote.branch, c["table_number"], c["scheduled_at"]):
                raise CheckoutError({"table": table_booked_message()})
            problem = checkout_problem(quote.branch, quote.lines)
            if problem:
                raise CheckoutError({"items": problem})
        if quote.promo:
            # Umumiy limit (usage_limit) hamma mijozlar orasida: promokod qatori ham qulflanadi
            promo = PromoCode.objects.select_for_update().get(pk=quote.promo.pk)
            error = promo.validate_for(user, quote.subtotal - quote.auto_discount)
            if error:
                raise CheckoutError({"promoCode": error})
        if user and referral_code:
            # Yangi mijoz (hali buyurtmasi yo'q) — taklif qilgan do'stiga bog'lanadi; buyurtmadan OLDIN tekshiriladi
            from .referral import attach_referrer

            attach_referrer(user, referral_code)
        order = Order.objects.create(
            user=user,
            branch=quote.branch,
            source=source,
            status=Order.Status.ACCEPTED if is_cash else Order.Status.PENDING_PAYMENT,
            customer_name=c["name"],
            phone=c["phone"],
            telegram_chat_id=getattr(user, "telegram_id", None),
            delivery_type=quote.order_type,
            address_text=(str(loc.get("address") or "")[:255]) if point else "",
            latitude=point[0] if point else None,
            longitude=point[1] if point else None,
            address_details=(str(data.get("addressDetails") or "")[:100]) if point else "",
            distance_km=quote.distance_km,
            comment=str(data.get("comment") or "")[:1000],
            table_number=c["table_number"],
            guests_count=c["guests"],
            scheduled_at=c["scheduled_at"],
            subtotal=quote.subtotal,
            delivery_price=quote.delivery_price,
            auto_discount=quote.auto_discount,
            auto_discount_note=quote.auto_discount_note[:120],
            promo_code=quote.promo,
            discount=quote.promo_discount,
            bonus_used=quote.bonus_used,
            total=quote.total,
            payment_method=c["payment"],
        )
        OrderItem.objects.bulk_create([
            OrderItem(
                order=order,
                product=line.product,
                product_name=line.display_name,
                size_label=line.size.display_name,
                base_price=line.base_price,
                half_product=line.half,
                dough=line.dough,
                components=line.product.combo_lines(),
                extras=[{"id": i.pk, "name": i.name, "price": str(i.price)} for i in line.ingredients],
                extras_price=sum((i.price for i in line.ingredients), ZERO),
                quantity=line.qty,
                is_gift=line.gift,
            )
            for line in quote.lines
        ])
        if quote.promo:
            quote.promo.mark_used()
        if user and quote.bonus_used:
            BonusTransaction.apply(user, -quote.bonus_used, BonusTransaction.Type.SPEND, order=order, comment=f"Buyurtma #{order.pk}")
        if user:
            AbandonedCart.objects.filter(user=user).delete()
            # Buyurtma berish — ofertani qabul qilish (FK 370-modda): qaysi hujjatlar versiyasiga va qachon rozi bo'lgani
            from apps.core.models import LegalPage

            version = LegalPage.current_version()
            if version and locked.terms_version != version:
                type(locked).objects.filter(pk=user.pk).update(terms_version=version, terms_accepted_at=now)

        # Filialning eng yaqin bo'sh (Online + GPS yoqilgan) kuryeriga avtomatik biriktirish.
        # Karta / Click — to'lov tasdiqlangach (apps.dashboard.finance_views.confirm_payment).
        from apps.branches.services import auto_assign

        auto_assign(order)

        from apps.notifications.telegram import notify_new_order

        transaction.on_commit(lambda: notify_new_order(order.pk))
        from apps.dashboard.realtime import order_event

        order_event(order, "new")
    return order


# ---------------------------------------------------------------- Brauzer uchun sozlamalar

def checkout_config(site: SiteSettings | None = None) -> dict:
    """
    Savatcha shu ma'lumot bilan narxni darhol (serverga so'rov yubormasdan) ko'rsatadi.
    Yakuniy summa baribir build_quote() da hisoblanadi.
    """
    site = site or SiteSettings.load()
    from apps.branches.models import Branch

    from apps.catalog.inventory import active_stops_by_branch

    branches = [b.to_public() for b in Branch.objects.active().prefetch_related("photos")]
    return {
        # {filial_id: [taom_id]} — savatcha "bu filialda vaqtincha yo'q" deb oldindan ogohlantiradi (yakuniy tekshiruv — serverda)
        "branchStops": {str(k): v for k, v in active_stops_by_branch().items()},
        "restaurant": {"lat": float(site.restaurant_lat), "lng": float(site.restaurant_lng), "address": site.address},
        # Ko'p filial: brauzer yetkazish narxini eng yaqin filialdan hisoblaydi (yakuniy summa — serverda)
        "branches": branches,
        "maxDistanceKm": float(site.max_delivery_distance_km),
        "freeDeliveryFrom": float(site.free_delivery_from),
        "minOrder": float(site.min_order_amount),
        "takeawayPercent": site.takeaway_discount_percent,
        "maxBonusPercent": site.max_bonus_payment_percent,
        "tableCount": site.table_count,
        "opening": f"{site.opening_time:%H:%M}",
        "closing": f"{site.closing_time:%H:%M}",
        "tariffs": [
            {"km": float(t.max_distance_km), "price": float(t.price), "minutes": t.estimated_minutes}
            for t in DeliveryTariff.objects.filter(is_active=True)
        ],
        "happyHours": [h.to_public() for h in HappyHour.objects.filter(is_active=True)] if site.happy_hours_enabled else [],
        "twoPlusOne": site.promo_2plus1_enabled,
        "zones": [z.to_public() for z in DeliveryZone.objects.filter(is_active=True)],
        "preorderDays": site.preorder_days_ahead,
        "preorderMinMinutes": PREORDER_MIN_MINUTES,
        "freePizzaSizeCm": FREE_PIZZA_SIZE_CM,
        "acceptOrders": site.accept_orders,
        # Bepul pitsa sifatida tanlash mumkin bo'lganlar (o'rtacha o'lchami bor pitsalar)
        "giftPizzas": [
            {"id": s.product_id, "name": s.product.name, "image": s.product.image.url if s.product.image else "", "price": float(s.price)}
            for s in ProductSize.objects.filter(size_cm=FREE_PIZZA_SIZE_CM, product__in=Product.objects.orderable())
            .select_related("product").order_by("product__sort_order", "product__name")
        ],
        "birthdayPercent": site.birthday_discount_percent,
        "upsell": upsell_items(),
    }


UPSELL_LIMIT = 8


def upsell_items() -> list:
    """
    Savatchadagi "Bunga qo'shing": ichimlik, sous, desert — pitsa ham, kombo ham bo'lmagan, hozir bor taomlar
    (mashhurlari birinchi). Brauzer savatchada allaqachon borlarini ko'rsatmaydi.
    """
    from django.db.models import Prefetch

    from .customer import cart_item

    products = (
        Product.objects.orderable()
        .filter(combo_items__isnull=True)
        .exclude(sizes__size_cm__isnull=False)
        .prefetch_related(Prefetch("sizes", queryset=ProductSize.objects.order_by("price")))
        .order_by("-is_popular", "sort_order", "name")
        .distinct()[:UPSELL_LIMIT]
    )
    out = []
    for p in products:
        size = p.default_size
        if size is not None:
            out.append(cart_item(p, size))
    return out


CART_MAX_LINES = 30
CART_LINE_KEYS = ("productId", "sizeId", "ingredientIds", "qty", "halfProductId", "dough")


def _valid_lines(raw_items) -> list:
    """Har bir qatorni alohida tekshiradi: tugagan / o'chirilgan taom butun savatchani buzmaydi, faqat o'zi tushib qoladi."""
    cleaned = [
        {k: raw.get(k) for k in CART_LINE_KEYS if raw.get(k) not in (None, "", [])}
        for raw in raw_items[:CART_MAX_LINES] if isinstance(raw, dict)
    ]
    if not cleaned:
        return []
    # Bitta parse_lines chaqiruvi (taomlar bitta so'rovda), yaroqsiz qatorlar o'rnida None
    lines = parse_lines(cleaned, lenient=True)
    return [(clean, line) for clean, line in zip(cleaned, lines) if line is not None]


def save_cart_snapshot(user, raw_items) -> None:
    """Mijozning shaxsiy savatchasi (static/js/app.js → cartChanged). Bo'sh bo'lsa — o'chiriladi."""
    if not isinstance(raw_items, list) or not raw_items:
        AbandonedCart.objects.filter(user=user).delete()
        return
    valid = _valid_lines(raw_items)
    if not valid:
        AbandonedCart.objects.filter(user=user).delete()
        return
    raw = [clean for clean, _line in valid]
    items = [{"name": line.display_name, "size": line.size.display_name, "qty": line.qty} for _clean, line in valid]
    total = sum((line.total for _clean, line in valid), ZERO)
    cart, created = AbandonedCart.objects.get_or_create(user=user, defaults={"items": items, "total": total, "lines": raw})
    if not created and (cart.lines != raw or cart.total != total):
        cart.items, cart.total, cart.lines, cart.reminded_at = items, total, raw, None
        cart.save()


def saved_cart_items(user) -> list:
    """
    Mijoz kirganda: serverdagi shaxsiy savatchasi brauzer formatida (narx, nom, rasm — hozirgi bazadan).
    Menyudan olib tashlangan / tugagan taomlar tushib qoladi.
    """
    from .customer import cart_item

    if not (user and user.is_authenticated and user.is_customer):
        return []
    cart = AbandonedCart.objects.filter(user=user).first()
    if cart is None or not cart.lines:
        return []
    return [
        cart_item(line.product, line.size, line.ingredients, line.qty, half=line.half, half_size=line.half_size, dough=line.dough)
        for _clean, line in _valid_lines(cart.lines)
    ]

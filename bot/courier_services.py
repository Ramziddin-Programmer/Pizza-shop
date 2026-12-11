"""
Kuryer boti (bot/courier_bot.py) va relay chat uchun ORM amallari (bot/handlers/courier.py, bot/handlers/chat.py).
Biznes-mantiq saytniki bilan bir xil: apps.dashboard.staff_views (Online, GPS, qadamlar), Order.set_status.

Kuryer kuryer botida User.courier_tg_id orqali taniladi (/login <login> <parol> bilan ulanadi).
Asosiy (mijoz) botdagi User.telegram_id bunga aralashmaydi.
"""
import html
from dataclasses import dataclass, field
from decimal import Decimal

from asgiref.sync import sync_to_async
from django.db.models import Q

from apps.accounts.models import User
from apps.notifications import telegram as tg
from apps.orders.models import Order, OrderMessage

ACTIVE = (Order.Status.ACCEPTED, Order.Status.COOKING, Order.Status.READY, Order.Status.ON_THE_WAY)
CHAT_RATE_LIMIT = 30  # bitta foydalanuvchidan daqiqasiga xabar


def _courier(telegram_id: int) -> User | None:
    return User.objects.filter(courier_tg_id=telegram_id, role=User.Role.COURIER, is_active=True).first()


@sync_to_async
def get_courier(telegram_id: int) -> User | None:
    """Kuryer botidagi middleware uchun: shu Telegramga /login qilgan faol kuryer (yoki None)."""
    return _courier(telegram_id)


@dataclass
class Card:
    """Kuryerga yuboriladigan buyurtma kartochkasi."""

    order_id: int
    text: str
    keyboard: list = field(default_factory=list)
    lat: float | None = None
    lng: float | None = None


def _card(order) -> Card:
    return Card(
        order.pk, tg.courier_card_text(order), tg.courier_keyboard(order),
        float(order.latitude) if order.latitude is not None else None,
        float(order.longitude) if order.longitude is not None else None,
    )


# ================================================================ Online / Offline / GPS

class StaffLinkError(Exception):
    pass


LOGIN_ATTEMPTS = 2  # bitta Telegramdan 15 daqiqada (parol va raqam xatolari birga)
# Bitta login (nishon hisob) ga barcha Telegramlardan jami: ko'p Telegram akkaunt ochib ham parolni taxmin qilib bo'lmaydi.
# 2 dan biroz ko'p — begona odam ikki marta xato yozib haqiqiy kuryerni ishdan chiqarib qo'ya olmasin.
TARGET_ATTEMPTS = 5
LOGIN_WINDOW = 15 * 60
BAD_LOGIN = "⛔ Login yoki parol noto'g'ri."
TOO_MANY = "⏳ Juda ko'p urinish. 15 daqiqadan keyin qayta urinib ko'ring."


def _attempts_key(tg_id: int) -> str:
    return f"courierbot:login:{tg_id}"


def _target_key(login: str) -> str:
    from apps.accounts.backends import normalize_phone

    login = (login or "").strip().lower()
    return f"courierbot:login-target:{normalize_phone(login) or login}"[:200]


def _check_attempts(tg_id: int, login: str | None = None) -> None:
    from django.core.cache import cache

    if cache.get(_attempts_key(tg_id), 0) >= LOGIN_ATTEMPTS:
        raise StaffLinkError(TOO_MANY)
    if login is not None and cache.get(_target_key(login), 0) >= TARGET_ATTEMPTS:
        raise StaffLinkError(TOO_MANY)


def _incr(key: str) -> None:
    from django.core.cache import cache

    if not cache.add(key, 1, timeout=LOGIN_WINDOW):
        try:
            cache.incr(key)
        except ValueError:  # shu orada muddati tugadi
            cache.add(key, 1, timeout=LOGIN_WINDOW)


def _fail(tg_id: int, login: str | None = None) -> None:
    _incr(_attempts_key(tg_id))
    if login is not None:
        _incr(_target_key(login))


@sync_to_async
def verify_credentials(tg_user, login: str, password: str) -> User:
    """
    1-qadam: /login <login> <parol> — menejer bergan ishchi login-parol. Hali ULANMAYDI: keyin Telegram tasdiqlagan
    raqam bazadagi kuryer raqamiga mos kelishi kerak (confirm_phone). Xato — StaffLinkError.
    Taxmin qilishdan himoya: bitta Telegramdan 15 daqiqada 2 urinish (parol va raqam xatolari birga),
    bitta loginga barcha Telegramlardan jami 5 urinish. Har bir xato Audit Log'ga yoziladi.
    Kuryer bo'lmagan / o'chirilgan hisob uchun ham xuddi shu umumiy javob: login-parol to'g'riligi oshkor bo'lmaydi.
    """
    from apps.accounts.backends import find_user, normalize_phone
    from apps.audit.models import AuditLog
    from apps.audit.services import ANONYMOUS, log_action

    login = (login or "").strip()[:254]
    _check_attempts(tg_user.id, login)
    candidates = [find_user(login)]
    phone = normalize_phone(login)
    if phone:  # telefon bilan yozilsa — xodim hisobi (mijoz profili emas)
        candidates = list(User.objects.filter(phone=phone, role=User.Role.COURIER)) or candidates
    user = next((u for u in candidates if u is not None and u.check_password(password or "")), None)
    if user is None or not user.is_active or not user.is_courier:
        _fail(tg_user.id, login)
        if user is None:
            User().set_password(password or "x")  # javob vaqti bo'yicha farq bo'lmasin
        target = user or next((u for u in candidates if u is not None), None)
        if target is not None and target.is_employee:
            log_action(AuditLog.Action.LOGIN_FAILED, target, actor=ANONYMOUS,
                       note=f"Kuryer boti: login muvaffaqiyatsiz (Telegram {tg_user.id})")
        raise StaffLinkError(BAD_LOGIN)
    return user


PHONE_MISMATCH = (
    "📵 Bu Telegram raqami sizning kuryer hisobingizdagi raqamga mos kelmadi.\n"
    "Menejeringizga murojaat qiling — u saytda raqamingizni to'g'rilab beradi."
)


@dataclass
class LoginResult:
    courier: User
    new_device: bool


@sync_to_async
def confirm_phone(tg_user, courier_id: int, contact_user_id: int, phone: str) -> LoginResult:
    """
    2-qadam: kuryer "📱 Raqamni tasdiqlash" bilan O'Z raqamini yuboradi (Telegram tasdiqlagan kontakt).
    Bazadagi kuryer raqamiga mos kelsa — Telegram kuryer hisobiga ulanadi, menejerga xabar boradi.
    """
    from django.core.cache import cache

    from apps.accounts.backends import normalize_phone
    from apps.audit.models import AuditLog
    from apps.audit.services import ANONYMOUS, log_action
    from apps.core.db import atomic_all

    _check_attempts(tg_user.id)
    if contact_user_id != tg_user.id:
        raise StaffLinkError("❗ Faqat o'zingizning raqamingizni tugma orqali yuboring.")
    courier = User.objects.filter(pk=courier_id, role=User.Role.COURIER, is_active=True).first()
    if courier is None:
        raise StaffLinkError(BAD_LOGIN)
    if not courier.phone or normalize_phone(phone) != courier.phone:
        _fail(tg_user.id)
        log_action(AuditLog.Action.LOGIN_FAILED, courier, actor=ANONYMOUS,
                   note=f"Kuryer boti: raqam mos kelmadi (Telegram {tg_user.id})")
        raise StaffLinkError(PHONE_MISMATCH)
    cache.delete(_attempts_key(tg_user.id))
    with atomic_all():
        User.objects.filter(courier_tg_id=tg_user.id).exclude(pk=courier.pk).update(courier_tg_id=None)
        courier = User.objects.select_for_update().get(pk=courier.pk)
        new_device = courier.courier_tg_id != tg_user.id
        courier.courier_tg_id = tg_user.id
        if not courier.telegram_username:
            courier.telegram_username = (tg_user.username or "")[:64]
        courier.save(update_fields=["courier_tg_id", "telegram_username"])
    log_action(AuditLog.Action.LOGIN, courier, actor=courier, note=f"Kuryer boti (Telegram {tg_user.id})")
    if new_device:
        tg.notify_courier_login(courier, tg_user.id, getattr(tg_user, "username", "") or "")
    return LoginResult(courier, new_device)


@dataclass
class KickResult:
    ok: bool
    text: str
    courier_chat: int | None = None


@sync_to_async
def kick_courier(courier_id: int, tg_id: int, presser_tg_id: int, *, from_admin_chat: bool) -> KickResult:
    """
    Menejer xabaridagi "🚫 Chiqarib yuborish": shu Telegram kuryer hisobidan uziladi va Offline qilinadi.
    Ruxsat: adminlar guruhi yoki shaxsiy Telegramidan — o'sha filial menejeri / Super Admin.
    Kuryer keyin boshqa Telegramdan kirgan bo'lsa (tg_id boshqa) — yangi kirishga tegilmaydi.
    """
    from apps.audit.models import AuditLog
    from apps.audit.services import log_action
    from apps.dashboard.staff_views import set_courier_online

    courier = User.objects.filter(pk=courier_id, role=User.Role.COURIER).first()
    if courier is None:
        return KickResult(False, "Kuryer topilmadi")
    presser = User.objects.filter(telegram_id=presser_tg_id, is_active=True).exclude(role=User.Role.CUSTOMER).first()
    allowed = from_admin_chat or (
        presser is not None
        and (presser.is_super_admin or (presser.is_manager and presser.branch_id and presser.branch_id == courier.branch_id))
    )
    if not allowed:
        return KickResult(False, "⛔ Ruxsat yo'q")
    if courier.courier_tg_id != tg_id:
        return KickResult(False, "Bu Telegram allaqachon uzilgan")
    if courier.is_online:
        from apps.branches.models import CourierShift

        set_courier_online(courier, False, reason=CourierShift.EndReason.MANAGER)
    courier.courier_tg_id = None
    courier.save(update_fields=["courier_tg_id"])
    log_action(AuditLog.Action.LOGOUT, courier, actor=presser,
               note=f"Kuryer botidan chiqarib yuborildi (Telegram {tg_id})")
    who = presser.display_name if presser else "admin guruhi"
    return KickResult(True, f"🚫 Chiqarib yuborildi ({who})", tg_id)


@sync_to_async
def logout_courier(telegram_id: int) -> bool:
    """/logout — Offline qilinadi va Telegram kuryer hisobidan uziladi."""
    from apps.dashboard.staff_views import set_courier_online

    courier = _courier(telegram_id)
    if courier is None:
        return False
    if courier.is_online:
        set_courier_online(courier, False)
    courier.courier_tg_id = None
    courier.save(update_fields=["courier_tg_id"])
    return True


@sync_to_async
def is_courier(telegram_id: int) -> bool:
    return _courier(telegram_id) is not None


@sync_to_async
def check_can_go_online(telegram_id: int) -> str | None:
    courier = _courier(telegram_id)
    if courier is None:
        return "⛔ Siz kuryer sifatida ulanmagansiz."
    if not courier.branch_id:
        return "❗ Siz filialga biriktirilmagansiz. Menejeringizga murojaat qiling."
    return None


@sync_to_async
def save_location(telegram_id: int, lat: float, lng: float, *, accuracy=None, heading=None, go_online=False,
                  live_period=None, sent_at=None) -> dict:
    """
    Telegram lokatsiyasi → CourierLocation. go_online — "🟢 Ishni boshlash" dan keyin kelgan lokatsiya.
    live_period — jonli lokatsiya muddati (soniya; 0x7FFFFFFF — cheksiz), sent_at — xabar yuborilgan vaqt.
    Javob: {"ok", "error", "online", "was_online"}.
    """
    from datetime import timedelta

    from django.utils import timezone
    from apps.dashboard.staff_views import save_courier_location, set_courier_online

    courier = _courier(telegram_id)
    if courier is None:
        return {"ok": False, "error": "⛔ Siz kuryer sifatida ulanmagansiz."}
    if not (-90 <= lat <= 90 and -180 <= lng <= 180):
        return {"ok": False, "error": "❗ Noto'g'ri koordinata."}
    if live_period:
        start = sent_at if sent_at is not None and timezone.is_aware(sent_at) else timezone.now()
        live_until = start + timedelta(days=365) if live_period >= 0x7FFFFFFF else start + timedelta(seconds=live_period)
    else:
        live_until = None
    save_courier_location(courier, lat, lng, accuracy=int(accuracy) if accuracy else None, heading=heading,
                          live_until=live_until)
    was_online = courier.is_online
    if go_online and not was_online:
        error = set_courier_online(courier, True)
        if error:
            return {"ok": False, "error": f"❗ {error}"}
    return {"ok": True, "online": courier.is_online, "was_online": was_online}


@sync_to_async
def go_offline(telegram_id: int) -> str:
    from apps.dashboard.staff_views import set_courier_online

    courier = _courier(telegram_id)
    if courier is None:
        return "⛔ Siz kuryer sifatida ulanmagansiz."
    if not courier.is_online:
        return "🔴 Siz allaqachon Offline'siz."
    set_courier_online(courier, False)
    active = Order.objects.filter(courier=courier, status__in=ACTIVE).count()
    tail = f"\n\n❗ Sizda hali {active} ta faol buyurtma bor — ularni yetkazib bering." if active else ""
    return "🔴 <b>Ish tugadi.</b> Yangi buyurtmalar biriktirilmaydi. Dam oling! 👋" + shift_summary(courier) + tail


def shift_summary(courier) -> str:
    """Smena yakuni (Offline bosilganda): yetkazilganlar, naqd, choychaqa va kassaga topshiriladigan summa."""
    from apps.branches import shifts
    from apps.branches.models import CourierShift
    from apps.dashboard.staff_views import courier_report

    shift = CourierShift.objects.filter(courier_id=courier.pk, ended_at__isnull=False).order_by("-ended_at").first()
    if shift is None:
        return ""
    m = tg.money
    h, mins = shifts.hours_minutes(shift.ended_at - shift.started_at)
    lines = [
        "", "", "🧾 <b>Smena yakuni</b>",
        f"⏱ Davomiyligi: {h} soat {mins} daqiqa",
        f"✅ Yetkazildi: <b>{shift.delivered_count} ta</b> · {m(shift.revenue)} so'm",
        f"   💵 Naqd: {m(shift.cash)} so'm · 💳 Karta / onlayn: {m(shift.card)} so'm",
        f"🛵 Yetkazish to'lovlari: {m(shift.fees)} so'm · 🎁 Choychaqa: {m(shift.tips)} so'm",
    ]
    due = courier_report(courier)
    if due["cashDue"]:
        lines.append(f"🏦 Kassaga topshirilishi kerak: <b>{m(due['cashDue'])} so'm</b> ({due['cashDueCount']} ta buyurtma)")
    return "\n".join(lines)


# ================================================================ Buyurtmalar va hisobot

@sync_to_async
def active_cards(telegram_id: int) -> list[Card] | None:
    courier = _courier(telegram_id)
    if courier is None:
        return None
    orders = (
        Order.objects.filter(courier=courier, status__in=ACTIVE)
        .select_related("branch").prefetch_related("items", "user", "courier").order_by("created_at")
    )
    return [_card(o) for o in orders]


@sync_to_async
def today_report(telegram_id: int) -> str:
    from apps.dashboard.staff_views import courier_report

    courier = _courier(telegram_id)
    if courier is None:
        return "⛔ Siz kuryer sifatida ulanmagansiz."
    r = courier_report(courier)
    m = tg.money
    lines = [
        f"💰 <b>Bugungi hisobot</b> — {html.escape(courier.display_name)}",
        "",
        f"✅ Yetkazilgan buyurtmalar: <b>{r['count']} ta</b>",
        f"🧾 Buyurtmalar summasi: <b>{m(r['total'])} so'm</b>",
        f"   💵 Naqd: {m(r['cash'])} so'm",
        f"   💳 Karta / onlayn: {m(r['card'])} so'm",
        f"🛵 Yetkazish to'lovlari: {m(r['fees'])} so'm",
        f"🎁 Choychaqa: {m(r['tips'])} so'm",
    ]
    if r["cashDue"]:
        lines += ["", f"🏦 Kassaga topshirilishi kerak: <b>{m(r['cashDue'])} so'm</b> ({r['cashDueCount']} ta buyurtma)"]
    lines += ["", "🟢 Holat: <b>Online</b>" if courier.is_online else "🔴 Holat: <b>Offline</b>"]
    return "\n".join(lines)


@dataclass
class StepResult:
    alert: str
    card: Card | None = None
    error: bool = False
    retry: bool = False  # noto'g'ri yetkazish kodi — yana kiritsa bo'ladi


@sync_to_async
def courier_step(telegram_id: int, order_id: int, action: str, code: str | None = None) -> StepResult:
    """
    ✅ Qabul qilaman / ❌ Ololmayman, 📦 Oldim → 🛵 Yo'ldaman → 📍 Keldim → ✅ Yetkazib berildi (yetkazish kodi bilan).
    Mijozga xabar — perform_courier_step / set_status.
    """
    from apps.dashboard.staff_views import perform_courier_step

    courier = _courier(telegram_id)
    if courier is None:
        return StepResult("⛔ Siz kuryer sifatida ulanmagansiz.", error=True)
    order = Order.objects.filter(pk=order_id, courier_id=courier.pk).first()
    if order is None:
        return StepResult("⛔ Bu buyurtma sizga biriktirilmagan.", error=True)
    from django.conf import settings

    from apps.dashboard.staff_views import check_delivery_code, delivery_code_required

    if action == "delivered" and order.status == Order.Status.ON_THE_WAY and delivery_code_required(order):
        error = check_delivery_code(courier, order, code)
        if error:
            retry = order.delivery_code_attempts < getattr(settings, "DELIVERY_CODE_MAX_ATTEMPTS", 5)
            return StepResult(f"❗ {error}", _card(tg._load(order_id)), error=True, retry=retry)
    error = perform_courier_step(courier, order, action, code=code)
    fresh = tg._load(order_id)
    if fresh is None or fresh.courier_id != courier.pk:
        # Rad etildi — kartochka tozalash (cleanup_courier_messages) orqali qisqa matnga almashadi
        return StepResult(f"❗ {error}" if error else "↩️ Buyurtma boshqa kuryerga o'tkazildi.", None, error=bool(error))
    card = _card(fresh)  # yangi holat → kartochka va keyingi tugma
    if error:
        return StepResult(f"❗ {error}", card, error=True)
    alert = {"accept": "✅ Qabul qildingiz — buyurtmani filialdan olib keting",
             "picked": "📦 Olindi — mijozga xabar berildi", "go": "🛵 Yo'ldasiz — mijozga xabar berildi",
             "arrived": "📍 Mijozga «kuryer keldi» xabari yuborildi", "delivered": "✅ Yetkazib berildi. Rahmat!"}[action]
    return StepResult(alert, card)


@sync_to_async
def set_language(telegram_id: int, lang: str) -> bool:
    """🌐 Bot tili (User.language — saytda ham shu til)."""
    if lang not in ("uz", "ru"):
        return False
    courier = _courier(telegram_id)
    if courier is None:
        return False
    courier.language = lang
    courier.save(update_fields=["language"])
    from bot.courier_i18n import forget

    forget(telegram_id)
    return True


@sync_to_async
def needs_delivery_code(telegram_id: int, order_id: int) -> bool:
    """"Yetkazib berildi" bosilganda: avval mijozdan kod so'raladimi."""
    from apps.dashboard.staff_views import delivery_code_required

    courier = _courier(telegram_id)
    order = Order.objects.filter(pk=order_id, courier_id=courier.pk).first() if courier else None
    return bool(order and order.status == Order.Status.ON_THE_WAY and delivery_code_required(order))


@sync_to_async
def remember_card(order_id: int, chat_id: int, message) -> None:
    """"📦 Faol buyurtmalarim" da yuborilgan kartochka / lokatsiya — buyurtma yopilganda tozalanadi."""
    tg.record_courier_message(order_id, chat_id, message, "loc" if getattr(message, "location", None) else "card")


# ================================================================ Relay chat

@dataclass
class ChatTarget:
    ok: bool
    error: str = ""
    order_id: int = 0
    role: str = ""  # courier / customer — kim yozyapti
    peer_chat_id: int | None = None
    peer_title: str = ""
    closed: bool = False


def _chat_target(order_id: int, telegram_id: int, side: str) -> ChatTarget:
    """side: "courier" — kuryer botidan yozilmoqda, "customer" — asosiy (mijoz) botdan."""
    order = Order.objects.prefetch_related("user", "courier").filter(pk=order_id).first()
    if order is None:
        return ChatTarget(False, "Buyurtma topilmadi.", closed=True)
    customer_id = tg.customer_chat_id(order)
    courier = order.courier if order.courier_id else None
    if side == "courier" and courier is not None and courier.courier_tg_id == telegram_id:
        role, peer, title = OrderMessage.Sender.COURIER, customer_id, "mijoz"
    elif side == "customer" and customer_id and int(customer_id) == telegram_id:
        role, peer, title = OrderMessage.Sender.CUSTOMER, tg.courier_chat(courier), "kuryer"
    else:
        return ChatTarget(False, "⛔ Bu buyurtma bo'yicha chat sizga tegishli emas.", closed=True)
    if not order.is_active or order.delivery_type != Order.DeliveryType.DELIVERY:
        return ChatTarget(False, f"🔒 Buyurtma #{order.pk} yakunlangan — chat yopildi.", order.pk, role, closed=True)
    if courier is None:
        return ChatTarget(False, "⏳ Buyurtmaga hali kuryer biriktirilmagan.", order.pk, role, closed=True)
    if not peer:
        # Ikkinchi tomon Telegramda emas — telefon raqamini beramiz
        phone = order.phone if role == OrderMessage.Sender.COURIER else (courier.phone or "")
        return ChatTarget(False, f"📵 {title.capitalize()} Telegram botga ulanmagan."
                          + (f" Qo'ng'iroq qiling: {html.escape(phone)}" if phone else ""), order.pk, role, closed=True)
    return ChatTarget(True, "", order.pk, role, int(peer), title)


@sync_to_async
def chat_open(order_id: int, telegram_id: int, side: str) -> ChatTarget:
    return _chat_target(order_id, telegram_id, side)


@dataclass
class Relay:
    target: ChatTarget
    header: str = ""
    limited: bool = False


@sync_to_async
def chat_record(order_id: int, telegram_id: int, side: str, *, kind: str, text: str = "", lat=None, lng=None) -> Relay:
    """Xabarni tekshiradi va bazaga yozadi. Yuborish — handler'da (bot API async)."""
    from apps.core.ratelimit import hit

    target = _chat_target(order_id, telegram_id, side)
    if not target.ok:
        return Relay(target)
    if not hit(f"botchat:{telegram_id}", CHAT_RATE_LIMIT, 60):
        return Relay(target, limited=True)
    OrderMessage.objects.create(
        order_id=order_id, sender=target.role, kind=kind, text=text[:4000],
        latitude=Decimal(str(lat)).quantize(Decimal("0.000001")) if lat is not None else None,
        longitude=Decimal(str(lng)).quantize(Decimal("0.000001")) if lng is not None else None,
    )
    if target.role == OrderMessage.Sender.COURIER:
        header = f"🛵 <b>Kuryerdan xabar</b> (buyurtma #{order_id}):"
    else:
        header = f"👤 <b>Mijozdan xabar</b> (buyurtma #{order_id}):"
    return Relay(target, header)


@sync_to_async
def mark_undelivered(order_id: int, telegram_id: int) -> None:
    """Telegram xabarni yetkaza olmadi (bot bloklangan va h.k.)."""
    msg = OrderMessage.objects.filter(order_id=order_id).order_by("-pk").first()
    if msg:
        msg.delivered = False
        msg.save(update_fields=["delivered"])


@sync_to_async
def customer_chat_orders(telegram_id: int) -> list[int]:
    """Mijozning kuryer bilan yozishish mumkin bo'lgan faol buyurtmalari ("📦 Mening buyurtmalarim" ostidagi tugmalar)."""
    user = User.objects.filter(telegram_id=telegram_id).first()
    q = Q(telegram_chat_id=telegram_id) | (Q(user=user) if user else Q(pk__in=[]))
    orders = Order.objects.filter(q, status__in=ACTIVE, delivery_type=Order.DeliveryType.DELIVERY, courier__isnull=False)
    return [o.pk for o in orders.prefetch_related("user", "courier") if tg.chat_available(o)]


@dataclass
class CustomerContact:
    order_id: int
    name: str
    phone: str
    can_chat: bool


@sync_to_async
def courier_contacts(telegram_id: int) -> list[CustomerContact] | None:
    """"💬 Mijozga yozish": kuryerning faol yetkazishlari — Telegramdagi mijozga chat, bo'lmasa telefon raqami."""
    courier = _courier(telegram_id)
    if courier is None:
        return None
    orders = (
        Order.objects.filter(courier=courier, status__in=ACTIVE, delivery_type=Order.DeliveryType.DELIVERY)
        .prefetch_related("user", "courier").order_by("created_at")
    )
    return [CustomerContact(o.pk, o.customer_name, o.phone, tg.chat_available(o)) for o in orders]

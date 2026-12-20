"""
Saytdan Telegramga xabar yuborish (Bot API, sendMessage).

Celery hali ulanmagan (6-bosqich) — shu sabab xabarlar fon oqimida (thread) yuboriladi, sahifa kutib qolmaydi.
TELEGRAM_BOT_TOKEN bo'sh bo'lsa hech narsa yuborilmaydi (faqat logga yoziladi).

Ikki bot: asosiy (mijozlar, admin guruhi) — TELEGRAM_BOT_TOKEN; kuryer boti — TELEGRAM_COURIER_BOT_TOKEN.
Kuryerga ketadigan hamma narsa (biriktirilgan buyurtma, "tayyor — olib keting") faqat kuryer boti orqali,
kuryerning kuryer botidagi Telegram ID siga (User.courier_tg_id) yuboriladi.
"""
import html
import json
import logging
import threading
import time
import urllib.error
import urllib.request

from django.conf import settings
from django.db import transaction
from django.db.models import Count, Q
from django.utils import timezone, translation

logger = logging.getLogger(__name__)
API = "https://api.telegram.org/bot{token}/{method}"
# Telegram cheklovi: bitta botdan sekundiga ~30 ta xabar
BROADCAST_DELAY = 0.05


class TelegramError(Exception):
    pass


MAIN, COURIER = "main", "courier"


def _token(bot: str) -> str:
    if bot == COURIER:
        return getattr(settings, "TELEGRAM_COURIER_BOT_TOKEN", "") or ""
    return settings.TELEGRAM_BOT_TOKEN or ""


def is_configured(bot: str = MAIN) -> bool:
    return bool(_token(bot))


def courier_bot_configured() -> bool:
    return is_configured(COURIER)


def courier_chat(courier) -> int | None:
    """Kuryerning kuryer botidagi chat ID si (bot sozlanmagan yoki kuryer /login qilmagan bo'lsa — None)."""
    return courier.courier_tg_id if courier is not None and courier.courier_tg_id and courier_bot_configured() else None


def call(method: str, payload: dict, *, bot: str = MAIN) -> dict:
    """Bot API metodini chaqiradi (bot="courier" — kuryer boti). Xato bo'lsa — TelegramError."""
    if not is_configured(bot):
        raise TelegramError(f"{'TELEGRAM_COURIER_BOT_TOKEN' if bot == COURIER else 'TELEGRAM_BOT_TOKEN'} sozlanmagan")
    if bot == COURIER and payload.get("chat_id"):
        from bot.courier_i18n import courier_lang, translate_payload

        payload = translate_payload(payload, courier_lang(payload["chat_id"]))
    req = urllib.request.Request(
        API.format(token=_token(bot), method=method),
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as res:  # noqa: S310 — manzil doimiy (api.telegram.org)
            return json.loads(res.read())
    except urllib.error.HTTPError as e:
        try:
            description = json.loads(e.read()).get("description", str(e))
        except ValueError:
            description = str(e)
        raise TelegramError(description) from None
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise TelegramError(str(e)) from None


def send_message(chat_id, text: str, *, buttons: list | None = None, keyboard: list | None = None, bot: str = MAIN) -> dict:
    """
    Bitta xabar. Xato bo'lsa — TelegramError.
    buttons — har bir tugma alohida qatorda; keyboard — tayyor qatorlar ro'yxati ([[btn, btn], [btn]]).
    """
    payload = {"chat_id": chat_id, "text": text, "parse_mode": "HTML", "disable_web_page_preview": True}
    rows = keyboard or ([[b] for b in buttons] if buttons else None)
    if rows:
        payload["reply_markup"] = {"inline_keyboard": rows}
    return call("sendMessage", payload, bot=bot)


def _run_with_db_cleanup(fn, *args):
    """Fon oqimi: o'z baza ulanishini ishlatadi va oxirida albatta yopadi (aks holda ulanishlar to'planib qoladi)."""
    from django.db import close_old_connections, connections

    close_old_connections()
    try:
        fn(*args)
    except Exception:  # noqa: BLE001 — fon vazifasi xatosi saytni buzmasin, lekin logga tushsin
        logger.exception("Fon vazifasi xatosi: %s", getattr(fn, "__name__", fn))
    finally:
        connections.close_all()


def run_in_background(fn, *args):
    threading.Thread(target=_run_with_db_cleanup, args=(fn, *args), daemon=True).start()


def money(d) -> str:
    return f"{d:,.0f}".replace(",", " ")


# ---------------------------------------------------------------- Yangi buyurtma → admin guruhi

# Guruhdagi boshqaruv tugmalari: (holat, tugma matni). callback_data: "order:<id>:<holat>" — bot/handlers/admin.py
ADMIN_ACTIONS = [
    ("accepted", "✅ Qabul qilish"),
    ("cooking", "👨‍🍳 Tayyorlanmoqda"),
    ("ready", "✅ Tayyor"),
    ("on_the_way", "🛵 Kuryerga berildi"),
    ("delivered", "🏁 Yetkazildi"),
    ("cancelled", "❌ Bekor qilish"),
]
STATUS_ICONS = {
    "pending_payment": "💳", "accepted": "✅", "cooking": "👨‍🍳", "ready": "📦", "on_the_way": "🛵", "delivered": "🏁", "cancelled": "❌",
}


def order_text(order) -> str:
    e = html.escape
    lines = [f"🍕 <b>Buyurtma #{order.pk}</b> — {e(order.get_delivery_type_display())} · {e(order.get_source_display())}"]
    lines.append(f"📌 Holat: <b>{STATUS_ICONS.get(order.status, '')} {e(order.get_status_display())}</b>")
    lines.append(f"👤 {e(order.customer_name)}, {e(order.phone)}")
    if order.delivery_type == order.DeliveryType.DELIVERY:
        lines.append(f"📍 {e(order.address_text or '—')}" + (f", {e(order.address_details)}" if order.address_details else ""))
        if order.latitude is not None:
            lines.append(f"🧭 <code>{order.latitude}, {order.longitude}</code> · {order.distance_km} km")
    elif order.delivery_type == order.DeliveryType.TABLE:
        when = timezone.localtime(order.scheduled_at).strftime("%d.%m %H:%M") if order.scheduled_at else "—"
        lines.append(f"🍽 Stol №{order.table_number}, {order.guests_count} kishi, {when}")
    if order.scheduled_at and order.delivery_type != order.DeliveryType.TABLE:
        lines.append(f"⏰ <b>Oldindan buyurtma: {timezone.localtime(order.scheduled_at):%d.%m %H:%M}</b>")
    lines.append("")
    for item in order.items.all():
        extras = f" (+{', '.join(e(x['name']) for x in item.extras)})" if item.extras else ""
        gift = " 🎁 <i>bepul</i>" if item.is_gift else ""
        lines.append(f"• {e(item.product_name)} {e(item.size_label)}{extras} × {item.quantity}{gift}")
        if item.notes:
            lines.append(f"   <i>{e(' · '.join(item.notes))}</i>")
    lines.append("")
    if order.auto_discount:
        lines.append(f"🎁 {e(order.auto_discount_note)}: −{money(order.auto_discount)}")
    if order.discount:
        lines.append(f"🏷 Promokod {e(order.promo_code.code if order.promo_code else '')}: −{money(order.discount)}")
    if order.delivery_price:
        lines.append(f"🚚 Yetkazish: {money(order.delivery_price)}")
    if order.bonus_used:
        lines.append(f"⭐ Keshbek: −{money(order.bonus_used)}")
    lines.append(f"💰 <b>Jami: {money(order.total)} so'm</b> · {e(order.get_payment_method_display())}")
    if order.comment:
        lines.append(f"💬 {e(order.comment)}")
    return "\n".join(lines)


def admin_keyboard(order) -> list:
    """Xarita havolalari + holatni o'zgartirish tugmalari (yakunlangan buyurtmada — faqat xarita)."""
    rows = []
    if order.map_links:
        rows.append([
            {"text": "🗺 Yandex Maps", "url": order.map_links["yandex"]},
            {"text": "🗺 Google Maps", "url": order.map_links["google"]},
        ])
    if order.is_active:
        buttons = [
            {"text": label, "callback_data": f"order:{order.pk}:{status}"}
            for status, label in ADMIN_ACTIONS
            # State machine: faqat keyingi mantiqiy holat va "Bekor qilish" (orqaga qaytarish tugmasi yo'q)
            if (status == "cancelled" or status == order.next_status)
            and not (status == "delivered" and courier_closes(order))
        ]
        rows += [buttons[i:i + 2] for i in range(0, len(buttons), 2)]
    return rows


def courier_closes(order) -> bool:
    """Yetkazib berish buyurtmasini faqat kuryer yopadi ("✅ Yetkazib berildi"); olib ketish / stol — xodimlar."""
    return order.delivery_type == order.DeliveryType.DELIVERY


def _load(order_id: int):
    from apps.orders.models import Order

    # user / courier — alohida so'rov (prefetch)
    return (
        Order.objects.select_related("promo_code", "branch").prefetch_related("items", "user", "courier")
        .filter(pk=order_id).first()
    )


def _send_new_order(order_id: int):
    from apps.orders.models import Order

    order = _load(order_id)
    if order is None or not settings.TELEGRAM_ADMIN_CHAT_ID:
        return
    try:
        res = send_message(settings.TELEGRAM_ADMIN_CHAT_ID, order_text(order), keyboard=admin_keyboard(order))
        Order.objects.filter(pk=order.pk).update(admin_message_id=res.get("result", {}).get("message_id"))
    except TelegramError as e:
        logger.warning("Buyurtma #%s Telegramga yuborilmadi: %s", order_id, e)
        return
    kitchen = getattr(settings, "TELEGRAM_KITCHEN_CHAT_ID", "")
    if kitchen and str(kitchen) != str(settings.TELEGRAM_ADMIN_CHAT_ID):
        try:
            send_message(kitchen, "👨‍🍳 <b>Oshxonaga yangi buyurtma</b>\n\n" + order_text(order))
        except TelegramError as e:
            logger.info("Oshxona guruhiga #%s yuborilmadi: %s", order_id, e)
    # Mijozga ham tasdiq (agar botga ulangan bo'lsa)
    chat_id = customer_chat_id(order)
    if chat_id:
        try:
            send_message(chat_id, customer_new_order_text(order), keyboard=track_keyboard(order))
        except TelegramError as e:
            logger.info("Mijozga #%s tasdig'i yuborilmadi: %s", order_id, e)


def notify_new_order(order_id: int):
    if is_configured():
        run_in_background(_send_new_order, order_id)


# ---------------------------------------------------------------- Holat o'zgarishi → mijoz + admin guruhi

STEP_LABELS = {"accepted": "Qabul qilindi", "cooking": "Tayyorlanmoqda", "ready": "Tayyor", "on_the_way": "Yo'lda", "delivered": "Yetkazildi"}
STEP_ICONS = {"accepted": "✅", "cooking": "👨‍🍳", "ready": "📦", "on_the_way": "🛵", "delivered": "🏁"}


def progress_bar(order) -> str:
    """Telegram uchun progress-bar: ✅ Qabul qilindi → 👨‍🍳 Tayyorlanmoqda → ⚪ Tayyor → ⚪ Yo'lda → ⚪ Yetkazildi."""
    step = order.status_step
    if not step:
        return ""
    flow = [str(s) for s in order.status_flow]
    labels = [STEP_LABELS[s] for s in flow]
    icons = [STEP_ICONS[s] for s in flow]
    parts = []
    for i, label in enumerate(labels):
        if i < step - 1:
            parts.append(f"✅ {label}")
        elif i == step - 1:
            parts.append(f"{icons[i]} <b>{label}</b>")
        else:
            parts.append(f"⚪ {label}")
    filled = round(10 * step / len(labels))
    return "🟧" * filled + "⬜" * (10 - filled) + "\n" + "\n".join(parts)


def track_url(order) -> str | None:
    """Mijozning jonli kuzatish sahifasi (SITE_URL bo'lsa) — egasining kaliti bilan (manzil va kuryer xaritasi ochiladi)."""
    from apps.orders.views import private_track_path

    base = (getattr(settings, "SITE_URL", "") or "").rstrip("/")
    if not base:
        return None
    with translation.override("uz"):  # prefikssiz yo'l (/orders/...), mijoz tili sahifada o'zi tanlanadi
        return f"{base}{private_track_path(order)}"


def chat_available(order) -> bool:
    """Relay chat (bot/handlers/chat.py): faol yetkazish; mijoz asosiy botda, kuryer kuryer botida."""
    return bool(
        order.is_active and order.delivery_type == order.DeliveryType.DELIVERY
        and order.courier_id and courier_chat(order.courier) and customer_chat_id(order)
    )


def track_keyboard(order) -> list | None:
    rows = []
    if chat_available(order):
        rows.append([{"text": "💬 Kuryerga xabar yozish", "callback_data": f"chat:{order.pk}"}])
    url = track_url(order)
    if url:
        rows.append([{"text": "📍 Buyurtmani kuzatish", "url": url}])
    return rows or None


def customer_chat_id(order):
    return order.telegram_chat_id or (order.user.telegram_id if order.user_id and order.user else None)


def customer_new_order_text(order) -> str:
    when = ""
    if order.scheduled_at and order.delivery_type != order.DeliveryType.TABLE:
        when = f"⏰ Oldindan buyurtma: <b>{timezone.localtime(order.scheduled_at):%d.%m %H:%M}</b>\n"
    return (
        f"🧾 <b>Buyurtmangiz #{order.pk} qabul qilindi!</b>\n"
        f"💰 Jami: {money(order.total)} so'm · {html.escape(order.get_payment_method_display())}\n{when}\n"
        f"{progress_bar(order)}\n\n"
        "Holati o'zgarganda shu yerga xabar yuboramiz."
    )


def courier_contact(order) -> str:
    """Mijozga: kuryerning ismi va telefoni (o'zaro aloqa uchun). Kuryerda telefon bo'lmasa — pitseriya raqami."""
    courier = order.courier
    if courier is None:
        return ""
    from apps.core.models import SiteSettings

    phone = courier.phone or SiteSettings.load().phone
    return f"\n\n🛵 Kuryer: <b>{html.escape(courier.display_name)}</b>\n📞 {html.escape(phone)}"


def completed_orders_count(order) -> int:
    """Mijozning yakunlangan (yetkazilgan) buyurtmalari soni — har "✅ Yetkazib berildi" da +1."""
    from apps.orders.models import Order

    if order.user_id:
        return Order.objects.filter(user_id=order.user_id, status=Order.Status.DELIVERED).count()
    if order.telegram_chat_id:
        return Order.objects.filter(telegram_chat_id=order.telegram_chat_id, status=Order.Status.DELIVERED).count()
    return 0


def delivery_code_line(order) -> str:
    """Mijozga: kuryerga aytiladigan yetkazish kodi (kuryer uni "Yetkazib berildi" da kiritadi)."""
    if order.delivery_code and order.is_active and getattr(settings, "DELIVERY_CODE_REQUIRED", True):
        return f"\n🔑 Kuryerga ushbu kodni ayting: <b>{order.delivery_code}</b>"
    return ""


def customer_status_text(order) -> str:
    n = order.pk
    is_delivery = order.delivery_type == order.DeliveryType.DELIVERY
    # Kuryer qadamlari: 📦 Oldim / 📍 Keldim (holat o'zgarmaydi, lekin mijozga darhol xabar boradi)
    if is_delivery and order.courier_id and order.status == order.Status.READY and order.picked_up_at:
        return (f"📦 Kuryer buyurtmangiz <b>#{n}</b> ni oldi — tez orada yo'lga chiqadi!"
                + courier_contact(order) + delivery_code_line(order) + f"\n\n{progress_bar(order)}")
    if is_delivery and order.courier_id and order.status == order.Status.ON_THE_WAY and order.arrived_at:
        return (f"📍 Kuryer manzilingizga yetib keldi! Buyurtma <b>#{n}</b> ni kutib oling."
                + courier_contact(order) + delivery_code_line(order))
    texts = {
        "accepted": f"✅ Buyurtmangiz <b>#{n}</b> qabul qilindi! Tez orada tayyorlashni boshlaymiz.",
        "cooking": f"👨‍🍳 Buyurtmangiz <b>#{n}</b> tayyorlanmoqda.",
        "ready": (
            f"📦 Buyurtmangiz <b>#{n}</b> tayyor! Kuryer olib ketishi bilan yo'lga chiqadi."
            if order.delivery_type == order.DeliveryType.DELIVERY
            else f"🛎 Buyurtmangiz <b>#{n}</b> tayyor — olib ketishingiz mumkin!"
        ),
        "on_the_way": (
            f"🛵 Kuryer yo'lda! Buyurtmangiz <b>#{n}</b> sizga qarab kelmoqda." + courier_contact(order)
            + delivery_code_line(order)
            if is_delivery
            else f"🛎 Buyurtmangiz <b>#{n}</b> tayyor — olib ketishingiz mumkin!"
        ),
        "delivered": (
            f"✅ Buyurtmangiz yetkazib berildi! Yoqimli ishtaha! 🍕\n(Buyurtma <b>#{n}</b>)"
            + ("\n💬 Kuryer bilan chat yopildi." if order.courier_id else "")
            if is_delivery
            else f"🍕 Buyurtma <b>#{n}</b> topshirildi. Yoqimli ishtaha!"
        )
        + (f"\n🎁 Keshbek: <b>+{money(order.bonus_earned)} so'm</b> hisobingizga tushdi." if order.bonus_earned else "")
        + (f"\n🏆 Yakunlangan buyurtmalaringiz: <b>{completed_orders_count(order)} ta</b>" if completed_orders_count(order) else ""),
        "cancelled": f"❌ Buyurtmangiz <b>#{n}</b> bekor qilindi. Savollar bo'lsa, biz bilan bog'laning."
        + (f"\n⭐ Sarflangan {money(order.bonus_used)} so'm keshbek ballari qaytarildi." if order.bonus_used and order.user_id else ""),
        "pending_payment": f"💳 Buyurtma <b>#{n}</b> to'lovni kutmoqda.",
    }
    text = texts.get(order.status, f"Buyurtma #{n}: {html.escape(order.get_status_display())}")
    bar = progress_bar(order)
    return f"{text}\n\n{bar}" if bar else text


def _send_status_change(order_id: int):
    order = _load(order_id)
    if order is None:
        return
    if not order.is_active and order.courier_messages:
        _cleanup_entries(order.pk, list(order.courier_messages), str(order.status))
    if order.status == order.Status.READY and order.delivery_type == order.DeliveryType.DELIVERY:
        if order.courier_id and not order.picked_up_at:
            _send_courier(order, ready=True)
        elif settings.TELEGRAM_ADMIN_CHAT_ID:
            try:
                send_message(settings.TELEGRAM_ADMIN_CHAT_ID, f"📦 Buyurtma <b>#{order.pk}</b> tayyor, lekin kuryer biriktirilmagan!")
            except TelegramError:
                pass
    chat_id = customer_chat_id(order)
    if chat_id:
        try:
            send_message(chat_id, customer_status_text(order), keyboard=track_keyboard(order) if order.is_active else None)
        except TelegramError as e:
            logger.info("Mijozga #%s holati yuborilmadi: %s", order_id, e)
    # Admin guruhidagi xabar: yangi holat va tugmalar
    if order.admin_message_id and settings.TELEGRAM_ADMIN_CHAT_ID:
        try:
            call("editMessageText", {
                "chat_id": settings.TELEGRAM_ADMIN_CHAT_ID,
                "message_id": order.admin_message_id,
                "text": order_text(order),
                "parse_mode": "HTML",
                "disable_web_page_preview": True,
                "reply_markup": {"inline_keyboard": admin_keyboard(order)},
            })
        except TelegramError as e:
            if "not modified" not in str(e):
                logger.info("Guruhdagi #%s xabari yangilanmadi: %s", order_id, e)


def notify_status_change(order_id: int):
    # Mijozga — asosiy bot, kuryerga ("tayyor — olib keting") — kuryer boti: bittasi bo'lsa ham yuboriladi
    if is_configured() or courier_bot_configured():
        run_in_background(_send_status_change, order_id)


def _send_customer_progress(order_id: int):
    order = _load(order_id)
    chat_id = customer_chat_id(order) if order is not None else None
    if not chat_id:
        return
    try:
        send_message(chat_id, customer_status_text(order), keyboard=track_keyboard(order) if order.is_active else None)
    except TelegramError as e:
        logger.info("Mijozga #%s kuryer xabari yuborilmadi: %s", order_id, e)


def notify_customer_progress(order_id: int):
    """Kuryer "📦 Oldim" / "📍 Keldim" bosganda (holat o'zgarmaydi) — mijozga darhol, kuryer telefoni bilan."""
    if is_configured():
        transaction.on_commit(lambda: run_in_background(_send_customer_progress, order_id))


# ---------------------------------------------------------------- Kuryerning shaxsiy Telegrami

def courier_text(order, *, ready: bool) -> str:
    e = html.escape
    head = f"📦 <b>Buyurtma #{order.pk} tayyor — olib keting!</b>" if ready else f"🛵 <b>Sizga buyurtma #{order.pk} biriktirildi</b>"
    lines = [head, "", f"👤 {e(order.customer_name)}", f"📞 Mijoz telefoni: {e(order.phone)}",
             f"📍 {e(order.address_text or '—')}" + (f", {e(order.address_details)}" if order.address_details else "")]
    links = order.map_links
    if links:
        lines.append(f'🗺 Lokatsiya: <a href="{e(links["yandex"])}">Yandex Maps</a> · <a href="{e(links["google"])}">Google Maps</a>')
    lines.append("")
    for item in order.items.all():
        lines.append(f"• {e(item.product_name)} {e(item.size_label)} × {item.quantity}")
        if item.components:
            lines.append(f"   <i>{e(' · '.join(map(str, item.components)))}</i>")
    pay = "naqd — pulni oling" if order.payment_method == order.PaymentMethod.CASH and order.payment_status != order.PaymentStatus.PAID else "to'langan"
    lines.append(f"\n💰 <b>{money(order.total)} so'm</b> · {pay}")
    lines.append(f"💳 To'lov turi: {e(order.get_payment_method_display())}")
    if order.comment:
        lines.append(f"💬 {e(order.comment)}")
    if order.delivery_code and getattr(settings, "DELIVERY_CODE_REQUIRED", True):
        lines.append("🔑 Topshirishda mijozdan 4 xonali kodni so'rang")
    base = (getattr(settings, "SITE_URL", "") or "").rstrip("/")
    if base:
        lines.append(f"\n📲 Kuryer paneli: {e(base)}/dashboard/courier/")
    return "\n".join(lines)


def awaiting_accept(order) -> bool:
    """Kuryer hali "Qabul qilaman" bosmagan (va buyurtmani olmagan)."""
    return bool(order.is_active and order.courier_id and order.courier_assigned_at
                and not order.courier_accepted_at and not order.picked_up_at)


# Kuryer qadamlari ketma-ket: har safar faqat KEYINGI tugma ko'rinadi (bot/handlers/courier.py xabarni yangilaydi)
COURIER_STEP_BUTTONS = {"picked": "📦 Oldim", "go": "🛵 Yo'ldaman", "arrived": "📍 Keldim", "delivered": "✅ Yetkazib berildi"}


def courier_next_action(order) -> str | None:
    if not order.is_active:
        return None
    if order.status == order.Status.ON_THE_WAY:
        return "delivered" if order.arrived_at else "arrived"
    if order.status in (order.Status.ACCEPTED, order.Status.COOKING, order.Status.READY):
        return "go" if order.picked_up_at else "picked"
    return None


def courier_keyboard(order) -> list:
    """Yo'nalish tugmalari + keyingi qadam + "💬 Mijozga xabar yozish" (mijoz Telegramda bo'lsa)."""
    rows = []
    links = order.map_links if order.is_active else None
    if links:
        rows.append([{"text": "🧭 Yandex yo'nalish", "url": links["yandex_route"]},
                     {"text": "🧭 Google yo'nalish", "url": links["google_route"]}])
    if awaiting_accept(order):
        rows.append([{"text": "✅ Qabul qilaman", "callback_data": f"cour:{order.pk}:accept"},
                     {"text": "❌ Ololmayman", "callback_data": f"cour:{order.pk}:decline"}])
        return rows
    action = courier_next_action(order)
    if action:
        rows.append([{"text": COURIER_STEP_BUTTONS[action], "callback_data": f"cour:{order.pk}:{action}"}])
    if chat_available(order):
        rows.append([{"text": "💬 Mijozga xabar yozish", "callback_data": f"chat:{order.pk}"}])
    return rows


def courier_status_line(order) -> str:
    if order.status == order.Status.DELIVERED:
        return "✅ <b>Yetkazib berildi</b> — rahmat!"
    if order.status == order.Status.CANCELLED:
        return "❌ <b>Buyurtma bekor qilindi</b>"
    if awaiting_accept(order):
        minutes = getattr(settings, "COURIER_ACCEPT_TIMEOUT_MINUTES", 3)
        return f"⏳ <b>Qabul qilasizmi?</b> {minutes} daqiqa ichida javob bermasangiz, buyurtma boshqa kuryerga o'tadi."
    if order.status == order.Status.ON_THE_WAY:
        return "📍 <b>Manzildasiz</b> — buyurtmani topshiring" if order.arrived_at else "🛵 <b>Yo'ldasiz</b>"
    if order.picked_up_at:
        return "📦 <b>Buyurtma sizda</b> — yo'lga chiqing"
    return f"⏳ Holat: <b>{html.escape(order.get_status_display())}</b>"


def courier_card_text(order) -> str:
    return courier_text(order, ready=order.status == order.Status.READY) + "\n\n" + courier_status_line(order)


def _send_courier(order, *, ready: bool):
    """Kuryer botiga: matn, xarita/yo'nalish, ketma-ket qadam tugmasi va lokatsiya (kuryer /login qilgan bo'lsa)."""
    chat_id = courier_chat(order.courier)
    if chat_id is None:
        return
    keyboard = courier_keyboard(order)
    try:
        res = send_message(chat_id, courier_card_text(order), keyboard=keyboard, bot=COURIER)
        record_courier_message(order.pk, chat_id, res, "card")
        if order.latitude is not None:
            res = call("sendLocation", {"chat_id": chat_id, "latitude": float(order.latitude), "longitude": float(order.longitude)}, bot=COURIER)
            record_courier_message(order.pk, chat_id, res, "loc")
    except TelegramError as e:
        logger.info("Kuryerga #%s yuborilmadi: %s", order.pk, e)


# ---------------------------------------------------------------- Kuryer chatidagi mijoz ma'lumotini tozalash

def _message_id(res) -> int | None:
    if isinstance(res, dict):
        res = res.get("result", res)
        return res.get("message_id") if isinstance(res, dict) else None
    return getattr(res, "message_id", None)


def record_courier_message(order_id: int, chat_id, res, kind: str) -> None:
    """Kuryerga yuborilgan kartochka / lokatsiya — buyurtma yopilganda tahrirlanadi yoki o'chiriladi."""
    from apps.orders.models import Order

    mid = _message_id(res)
    if not mid:
        return
    with transaction.atomic():
        order = Order.objects.select_for_update().only("courier_messages").filter(pk=order_id).first()
        if order is None:
            return
        order.courier_messages = [*(order.courier_messages or []), [int(chat_id), int(mid), kind]][-20:]
        order.save(update_fields=["courier_messages"])


CLEANUP_TEXT = {
    "delivered": "✅ Buyurtma #{id} yetkazildi. Rahmat!",
    "cancelled": "❌ Buyurtma #{id} bekor qilindi.",
    "reassigned": "↪️ Buyurtma #{id} boshqa kuryerga o'tkazildi.",
    "declined": "↩️ Buyurtma #{id} dan voz kechdingiz.",
    "timeout": "⏱ Buyurtma #{id} ni vaqtida qabul qilmadingiz — u boshqa kuryerga berildi.",
}


def _cleanup_entries(order_id: int, entries: list, reason: str) -> None:
    """Kartochka → qisqa matn (mijoz ismi, telefoni, manzili qolmaydi), lokatsiya xabari → o'chiriladi."""
    from apps.orders.models import Order

    if not entries:
        return
    if courier_bot_configured():
        text = CLEANUP_TEXT.get(reason, "Buyurtma #{id} yopildi.").format(id=order_id)
        for chat_id, mid, kind in entries:
            try:
                if kind == "loc":
                    call("deleteMessage", {"chat_id": chat_id, "message_id": mid}, bot=COURIER)
                else:
                    call("editMessageText", {"chat_id": chat_id, "message_id": mid, "text": text}, bot=COURIER)
            except TelegramError as e:
                if kind == "loc":  # 48 soatdan eski xabarni o'chirib bo'lmaydi — hech bo'lmasa bo'shatamiz
                    logger.info("Kuryer xabari #%s o'chirilmadi: %s", order_id, e)
    done = {(c, m) for c, m, _k in entries}
    with transaction.atomic():
        order = Order.objects.select_for_update().only("courier_messages").filter(pk=order_id).first()
        if order is not None:
            order.courier_messages = [x for x in (order.courier_messages or []) if (x[0], x[1]) not in done]
            order.save(update_fields=["courier_messages"])


def cleanup_courier_messages(order_id: int, *, reason: str) -> None:
    """Hozirgi (eski kuryerga tegishli) yozuvlar tranzaksiyadan keyin tozalanadi; keyin yuborilgan yangilariga tegilmaydi."""
    from apps.orders.models import Order

    entries = list(Order.objects.filter(pk=order_id).values_list("courier_messages", flat=True).first() or [])
    if entries:
        transaction.on_commit(lambda: run_in_background(_cleanup_entries, order_id, entries, reason))


# ---------------------------------------------------------------- Xizmat xabarlari: menejerlar va kuryer

def branch_staff_chats(branch_id) -> list:
    """Admin guruhi + filial menejerlarining shaxsiy Telegrami (asosiy bot)."""
    from apps.accounts.models import User

    chats = [settings.TELEGRAM_ADMIN_CHAT_ID] if settings.TELEGRAM_ADMIN_CHAT_ID else []
    if branch_id:
        chats += list(User.objects.filter(role=User.Role.MANAGER, branch_id=branch_id, is_active=True,
                                          telegram_id__isnull=False).values_list("telegram_id", flat=True))
    return chats


def notify_branch_staff(branch_id, text: str) -> None:
    if not is_configured():
        return

    def _go():
        for chat in branch_staff_chats(branch_id):
            try:
                send_message(chat, text)
            except TelegramError as e:
                logger.info("Xodimga xabar yuborilmadi: %s", e)

    transaction.on_commit(lambda: run_in_background(_go))


COURIER_NOTICES = {
    "stale_offline": ("📡 Lokatsiyangiz uzoq vaqt yangilanmadi — siz <b>Offline</b> qilindingiz, yangi buyurtmalar "
                      "kelmaydi.\nIshni davom ettirish uchun «🟢 Online» ni bosing."),
    "accept_timeout": "⏱ Buyurtma #{order_id} ni vaqtida qabul qilmadingiz — u boshqa kuryerga berildi.",
    "live_ending": ("📡 Jonli lokatsiyangiz {minutes} daqiqadan keyin tugaydi. Davom ettirish uchun 📎 → Lokatsiya → "
                    "«Jonli lokatsiyani ulashish» ni qayta yuboring."),
}


def notify_courier_text(courier_id: int, kind: str, **kw) -> None:
    """Kuryer botiga xizmat xabari (Offline qilindi, qabul qilish vaqti tugadi, jonli lokatsiya tugayapti)."""
    from apps.accounts.models import User

    if not courier_bot_configured():
        return
    chat = User.objects.filter(pk=courier_id).values_list("courier_tg_id", flat=True).first()
    if not chat:
        return
    text = COURIER_NOTICES[kind].format(**kw)

    def _go():
        try:
            send_message(chat, text, bot=COURIER)
        except TelegramError as e:
            logger.info("Kuryerga xabar yuborilmadi: %s", e)

    transaction.on_commit(lambda: run_in_background(_go))


def _send_courier_assigned(order_id: int):
    order = _load(order_id)
    if order is not None and order.courier_id and order.is_active:
        _send_courier(order, ready=order.status == order.Status.READY)


def notify_courier_assigned(order_id: int):
    """Kuryer biriktirilganda (tranzaksiyadan keyin) — kuryer botiga."""
    if courier_bot_configured():
        transaction.on_commit(lambda: run_in_background(_send_courier_assigned, order_id))


def notify_staff(text: str):
    """Admin guruhiga xizmat xabari (masalliq tugadi, tadbirga ariza...). Tranzaksiyadan keyin, fon oqimida."""
    if is_configured() and settings.TELEGRAM_ADMIN_CHAT_ID:
        def _go():
            try:
                send_message(settings.TELEGRAM_ADMIN_CHAT_ID, text)
            except TelegramError as e:
                logger.info("Admin guruhiga xabar yuborilmadi: %s", e)

        transaction.on_commit(lambda: run_in_background(_go))


def courier_login_recipients(courier) -> list:
    """Kuryer kirgani haqida xabar: adminlar guruhi + filial menejerlari (asosiy botga ulangan shaxsiy Telegrami)."""
    return branch_staff_chats(courier.branch_id)


def notify_courier_login(courier, tg_id: int, tg_username: str = ""):
    """Kuryer botga YANGI Telegramdan kirdi — menejer xabardor bo'ladi va xohlasa "🚫 Chiqarib yuborish" ni bosadi."""
    if not is_configured():
        return
    e = html.escape
    tg = f"@{e(tg_username)}" if tg_username else f"ID {tg_id}"
    text = (
        f"🛵 <b>{e(courier.display_name)}</b> kuryer botga kirdi (yangi qurilma).\n"
        f"📱 Telegram: {tg} · raqam tasdiqlandi: {e(courier.phone or '')}\n"
        f"🕒 {timezone.localtime():%d.%m.%Y %H:%M}\n\n"
        "Bu siz bilgan kuryer bo'lmasa — chiqarib yuboring."
    )
    button = [{"text": "🚫 Chiqarib yuborish", "callback_data": f"ckick:{courier.pk}:{tg_id}"}]

    def _go():
        for chat in courier_login_recipients(courier):
            try:
                send_message(chat, text, buttons=button)
            except TelegramError as err:
                logger.info("Kuryer kirishi haqida xabar yuborilmadi (%s): %s", chat, err)

    run_in_background(_go)


# ---------------------------------------------------------------- Aksiya xabarlari (rassilka)

def broadcast_recipients(audience: str, *, min_orders: int = 3, abandoned_hours: int = 2, branch=None):
    """
    Telegram'ga ulangan (telegram_id bor) mijozlar ro'yxati.
    branch berilsa (menejer yuborgan xabar) — faqat shu filialdan kamida bitta buyurtma bergan mijozlar.
    """
    from apps.accounts.models import User
    from apps.orders.models import Order, PromoBroadcast

    from apps.orders.models import AbandonedCart

    users = User.objects.filter(role=User.Role.CUSTOMER, is_active=True, telegram_id__isnull=False)
    # Avval ID lar olinadi, keyin mijozlar (FK cheklovsiz — JOIN ishlatilmaydi)
    if audience == PromoBroadcast.Audience.ABANDONED:
        cutoff = timezone.now() - timezone.timedelta(hours=abandoned_hours)
        ids = AbandonedCart.objects.filter(updated_at__lte=cutoff, reminded_at__isnull=True).values_list("user_id", flat=True)
        users = users.filter(pk__in=list(ids))
    elif audience == PromoBroadcast.Audience.REGULAR:
        users = users.filter(pk__in=regular_customer_ids(min_orders, branch=branch))
    elif audience == PromoBroadcast.Audience.TOP:
        users = users.filter(pk__in=[u.pk for u in top_customers(100)])
    if branch is not None:
        users = users.filter(pk__in=list(
            Order.objects.filter(branch=branch, user__isnull=False).values_list("user_id", flat=True).distinct()
        ))
    return users


def regular_customer_ids(min_orders: int, branch=None) -> list:
    """Kamida N ta yetkazilgan buyurtmasi bor mijozlar ID lari (branch — faqat shu filial buyurtmalari)."""
    from apps.orders.models import Order

    qs = Order.objects.filter(user__isnull=False, status=Order.Status.DELIVERED)
    if branch is not None:
        qs = qs.filter(branch=branch)
    return list(
        qs.values("user_id").annotate(n=Count("id")).filter(n__gte=min_orders).values_list("user_id", flat=True)
    )


def top_customers(limit: int = 100):
    """Eng ko'p yetkazilgan buyurtma bergan mijozlar (teng bo'lsa — ko'proq summa)."""
    from django.db.models import Max, Sum

    from apps.accounts.models import User
    from apps.orders.models import Order

    # Avval buyurtmalar agregati, keyin mijozlar olinadi va tartib saqlanadi
    stats = list(
        Order.objects.filter(status=Order.Status.DELIVERED, user__isnull=False)
        .values("user_id")
        .annotate(delivered_count=Count("id"), spent=Sum("total"))
        .order_by("-delivered_count", "-spent")
    )
    users = User.objects.in_bulk([s["user_id"] for s in stats])
    last = dict(
        Order.objects.filter(user_id__in=list(users)).values("user_id").annotate(m=Max("created_at")).values_list("user_id", "m")
    )
    out = []
    for s in stats:
        user = users.get(s["user_id"])
        if user is None or not user.is_active or user.role != User.Role.CUSTOMER:
            continue
        user.delivered_count, user.spent, user.last_order = s["delivered_count"], s["spent"], last.get(user.pk)
        out.append(user)
        if len(out) >= limit:
            break
    return out


def personalize(text: str, user) -> str:
    """{name} va {cart} o'rinbosarlari. Matnning qolgan qismi HTML sifatida emas, oddiy matn sifatida yuboriladi."""
    cart = ""
    saved = getattr(user, "saved_cart", None) if hasattr(user, "saved_cart") else None
    if saved is not None:
        cart = ", ".join(f"{i['name']} × {i['qty']}" for i in saved.items)
    return html.escape(text).replace("{name}", html.escape(user.display_name)).replace("{cart}", html.escape(cart))


def run_broadcast(broadcast_id: int):
    from apps.orders.models import AbandonedCart, PromoBroadcast

    b = PromoBroadcast.objects.get(pk=broadcast_id)
    users = list(broadcast_recipients(b.audience, min_orders=b.min_orders, abandoned_hours=b.abandoned_hours, branch=b.branch))
    sent = failed = 0
    last_error = ""
    button = [{"text": "🍕 Buyurtma berish", "url": settings.SITE_URL}] if getattr(settings, "SITE_URL", "") else None
    for user in users:
        try:
            send_message(user.telegram_id, personalize(b.message, user), buttons=button)
            sent += 1
            if b.audience == PromoBroadcast.Audience.ABANDONED:
                AbandonedCart.objects.filter(user=user).update(reminded_at=timezone.now())
        except TelegramError as e:
            failed += 1
            last_error = str(e)[:255]
        time.sleep(BROADCAST_DELAY)
    PromoBroadcast.objects.filter(pk=b.pk).update(
        recipients=len(users), sent=sent, failed=failed, error=last_error, finished_at=timezone.now()
    )

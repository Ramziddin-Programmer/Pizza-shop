"""Bot matnlari va formatlash."""
import html

from django.utils import timezone

from apps.notifications.telegram import STATUS_ICONS, money

BTN_MENU = "🍕 Menyu / Buyurtma berish"
BTN_ORDERS = "📦 Mening buyurtmalarim"
BTN_BONUS = "🎁 Keshbek ballarim"
BTN_PHONE = "📱 Telefon raqamni yuborish"
BTN_AI = "✨ Men uchun tavsiya"


def welcome(name: str, site_name: str, has_phone: bool, has_webapp: bool) -> str:
    lines = [
        f"Assalomu alaykum, <b>{html.escape(name)}</b>! 👋",
        "",
        f"<b>{html.escape(site_name)}</b> ga xush kelibsiz 🍕",
        "Issiq va mazali pitsalar — 30 daqiqada eshigingizgacha!",
        "",
    ]
    if has_webapp:
        lines.append(f"👇 <b>{BTN_MENU}</b> tugmasini bosing — menyu Telegram ichida ochiladi, parol kerak emas.")
    else:
        lines.append("⚠️ Menyu (Web App) hali sozlanmagan: .env dagi WEBAPP_URL HTTPS manzil bo'lishi kerak.")
    lines.append(f"{BTN_ORDERS} — buyurtmangiz holati, {BTN_BONUS} — keshbek balansi.")
    if not has_phone:
        lines += ["", f"📱 Buyurtmalaringiz va keshbek saytdagi profilingiz bilan bog'lanishi uchun <b>{BTN_PHONE}</b> tugmasini bosing."]
    return "\n".join(lines)


def order_line(order) -> str:
    when = timezone.localtime(order.created_at).strftime("%d.%m.%Y %H:%M")
    icon = STATUS_ICONS.get(order.status, "•")
    items = ", ".join(f"{html.escape(i.product_name)} × {i.quantity}" for i in order.items.all())
    head = f"{icon} <b>#{order.pk}</b> · {when}\n    {html.escape(order.get_status_display())} · {money(order.total)} so'm"
    progress = ""
    if order.status_step:
        progress = "\n    " + "🟢" * order.status_step + "⚪" * (len(order.STATUS_FLOW) - order.status_step)
    return f"{head}{progress}\n    <i>{items}</i>"


def orders_list(orders) -> str:
    if not orders:
        return f"📦 Sizda hali buyurtmalar yo'q.\n\n{BTN_MENU} tugmasi orqali birinchi buyurtmangizni bering! 🍕"
    active = [o for o in orders if o.is_active]
    done = [o for o in orders if not o.is_active]
    parts = ["📦 <b>Mening buyurtmalarim</b>"]
    if active:
        parts += ["", "⏳ <b>Joriy:</b>"] + [order_line(o) for o in active]
    if done:
        parts += ["", "🗂 <b>Oldingilar:</b>"] + [order_line(o) for o in done]
    return "\n".join(parts)


def bonus(user, txs, site) -> str:
    if user is None:
        return "🎁 Avval /start bosing."
    lines = [
        "🎁 <b>Keshbek ballarim</b>",
        "",
        f"💰 Balans: <b>{money(user.bonus_balance)} so'm</b>",
        f"Har bir buyurtmadan <b>{site.cashback_percent}%</b> keshbek qaytadi.",
        f"Keyingi buyurtmaning <b>{site.max_bonus_payment_percent}%</b> gacha qismini ballar bilan to'lash mumkin.",
    ]
    if txs:
        lines += ["", "🧾 <b>So'nggi harakatlar:</b>"]
        for tx in txs:
            when = timezone.localtime(tx.created_at).strftime("%d.%m")
            sign = "+" if tx.amount >= 0 else "−"
            lines.append(f"{when} · {sign}{money(abs(tx.amount))} · {html.escape(tx.get_type_display())}")
    return "\n".join(lines)


def recommendation(rec: dict | None) -> str:
    """✨ AI tavsiya (apps/catalog/recommend.py → Recommendation.to_public)."""
    if not rec:
        return "🍕 Hozircha tavsiya yo'q — menyuni ochib ko'ring!"
    head = "✨ <b>AI tavsiyasi — siz uchun maxsus</b>" if rec["kind"] == "personal" else "🔥 <b>Bozor xiti</b>"
    tags = " ".join(f"{t['emoji']} {t['name']}" for t in rec["tags"])
    lines = [
        head,
        "",
        html.escape(rec["text"], quote=False),
        "",
        f"🍕 <b>{html.escape(rec['name'], quote=False)}</b> {html.escape(rec['sizeLabel'], quote=False)} — <b>{money(rec['price'])} so'm</b>",
    ]
    if tags:
        lines.append(html.escape(tags, quote=False))
    lines += ["", f"👇 <b>{BTN_MENU}</b> tugmasi orqali savatchaga qo'shing."]
    return "\n".join(lines)


# ---------------------------------------------------------------- Kuryer boti menyusi (bot/courier_bot.py, bot/handlers/courier.py)
BTN_ONLINE = "🟢 Ishni boshlash (Online)"
BTN_OFFLINE = "🔴 Ishni tugatish (Offline)"
BTN_COURIER_ORDERS = "📦 Faol buyurtmalarim"  # kuryer botida: o'ziga biriktirilganlar
BTN_CHAT_CUSTOMER = "💬 Mijozga yozish"
BTN_REPORT = "💰 Bugungi hisobot"
BTN_LOGOUT = "🚪 Chiqish (Logout)"
BTN_LANG = "🌐 Til / Язык"
BTN_SEND_LOCATION = "📍 Joylashuvni yuborish"
BTN_BACK = "↩️ Orqaga"

# ---------------------------------------------------------------- Relay chat (bot/handlers/chat.py)
BTN_CHAT_CLOSE = "❌ Chatni yopish"
BTN_CHAT_LOCATION = "📍 Lokatsiyamni yuborish"

LIVE_LOCATION_HINT = (
    "💡 Buyurtmalar avtomatik tushib turishi uchun <b>jonli lokatsiya</b> ulashing:\n"
    "📎 → <b>Joylashuv</b> → <b>Jonli joylashuvni ulashish</b> (8 soat). Koordinatangiz o'zi yangilanib turadi."
)

# ---------------------------------------------------------------- Kuryer boti: kirishda raqamni tasdiqlash
BTN_CONFIRM_PHONE = "📱 Raqamni tasdiqlash"

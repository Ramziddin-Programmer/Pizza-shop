"""Adminlar guruhi: buyurtma tugmalari (holatni o'zgartirish) va /chatid."""
from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message, ReplyKeyboardRemove
from asgiref.sync import sync_to_async

from apps.notifications.telegram import admin_keyboard
from apps.orders.models import Order
from bot import config, services
from bot.keyboards import cancel_confirm

router = Router(name="admin")


@router.message(Command("chatid"))
async def chat_id(message: Message):
    """Guruh ID sini bilish uchun: botni guruhga qo'shib, /chatid yozing → .env: TELEGRAM_ADMIN_CHAT_ID."""
    await message.reply(
        f"Chat ID: <code>{message.chat.id}</code>\n"
        f".env → <code>TELEGRAM_ADMIN_CHAT_ID={message.chat.id}</code>"
    )


@sync_to_async
def _order_keyboard(order_id: int) -> InlineKeyboardMarkup | None:
    order = Order.objects.filter(pk=order_id).first()
    return InlineKeyboardMarkup.model_validate({"inline_keyboard": admin_keyboard(order)}) if order else None


@router.callback_query(F.data.startswith("order:"))
async def order_action(callback: CallbackQuery):
    # Faqat .env dagi adminlar guruhidan bosilgan tugmalar qabul qilinadi
    if callback.message is None or callback.message.chat.id != config.admin_chat_id():
        await callback.answer("⛔ Ruxsat yo'q", show_alert=True)
        return
    parts = callback.data.split(":")
    try:
        order_id, action = int(parts[1]), parts[2]
    except (IndexError, ValueError):
        await callback.answer()
        return
    confirmed = len(parts) > 3 and parts[3] == "yes"

    if action == "cancelled" and not confirmed:
        await callback.message.edit_reply_markup(reply_markup=cancel_confirm(order_id))
        await callback.answer(f"#{order_id} ni bekor qilishni tasdiqlang")
        return
    if action == "back":
        await callback.message.edit_reply_markup(reply_markup=await _order_keyboard(order_id))
        await callback.answer()
        return

    ok, text = await services.change_order_status(order_id, action, callback.from_user)
    # Muvaffaqiyatli bo'lsa xabar matni va tugmalar Django tomonida yangilanadi (notify_status_change),
    # mijozga ham o'sha yerdan xabar boradi. Xato bo'lsa — eski tugmalarni qaytaramiz.
    if not ok and action == "cancelled":
        await callback.message.edit_reply_markup(reply_markup=await _order_keyboard(order_id))
    await callback.answer(("✅ " if ok else "⚠️ ") + text, show_alert=not ok)


@router.callback_query(F.data.startswith("ckick:"))
async def courier_kick(callback: CallbackQuery):
    """
    "🚫 Chiqarib yuborish" — kuryer kuryer botiga yangi Telegramdan kirgani haqidagi xabarda (adminlar guruhida yoki
    filial menejerining shaxsiy chatida). Ruxsat: adminlar guruhi, o'sha filial menejeri yoki Super Admin.
    """
    import html

    from aiogram.exceptions import TelegramAPIError

    from bot import courier_services, peers

    try:
        _, courier_id, tg_id = callback.data.split(":")
        courier_id, tg_id = int(courier_id), int(tg_id)
    except ValueError:
        await callback.answer()
        return
    from_admin_chat = callback.message is not None and callback.message.chat.id == config.admin_chat_id()
    res = await courier_services.kick_courier(courier_id, tg_id, callback.from_user.id, from_admin_chat=from_admin_chat)
    await callback.answer(res.text, show_alert=not res.ok)
    if not res.ok:
        return
    if callback.message is not None and callback.message.text:
        try:
            await callback.message.edit_text(f"{html.escape(callback.message.text)}\n\n<b>{html.escape(res.text)}</b>")
        except TelegramAPIError:
            pass
    courier_bot = peers.bot_for("courier", callback.bot)
    if courier_bot is not None and res.courier_chat:
        try:
            await courier_bot.send_message(
                res.courier_chat,
                "⛔ <b>Menejer sizni kuryer botidan chiqardi.</b> Siz Offline'siz.\n"
                "Xato bo'lsa menejeringizga murojaat qiling. Qayta kirish: <code>/login login parol</code>",
                reply_markup=ReplyKeyboardRemove(),
            )
        except TelegramAPIError:
            pass

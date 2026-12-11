"""
Mijoz ↔ kuryer relay chat (faol yetkazish buyurtmasi davomida) — ikki bot orqali:

  Mijoz:  asosiy botda "💬 Kuryerga xabar yozish"  → xabar KURYER BOTI orqali kuryerga yetadi;
  Kuryer: kuryer botida "💬 Mijozga xabar yozish" → xabar ASOSIY BOT orqali mijozga yetadi.

Tugma bosilgach — chat rejimi (FSM): yozilgan matn / lokatsiya / rasm / ovozli xabar ikkinchi tomonga
yetkaziladi ("🛵 Kuryerdan xabar: …", "👤 Mijozdan xabar: …"), nusxasi bazada (OrderMessage).
Kelgan xabar ostidagi "💬 Javob yozish" — darhol chat rejimiga o'tkazadi.
Fayl ID lari faqat o'z boti ichida amal qiladi — media boshqa botga qayta yuklab yuboriladi.

    make_chat_router("customer")  — asosiy botda (bot/main.py)
    make_chat_router("courier")   — kuryer botida (bot/courier_bot.py)
"""
import html
import logging

from aiogram import Bot, F, Router
from aiogram.enums import ChatType
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import BufferedInputFile, CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from bot import courier_services as cs
from bot import peers, texts
from bot.keyboards import chat_keyboard, courier_menu, main_menu

log = logging.getLogger(__name__)


class ChatStates(StatesGroup):
    active = State()  # data: chat_order — buyurtma ID


def reply_button(order_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="💬 Javob yozish", callback_data=f"chat:{order_id}")]])


async def relay_media(message: Message, dst: Bot, peer: int) -> None:
    """Rasm / ovoz / video / fayl: bitta bot ichida — copy_message, boshqa botga — yuklab olib qayta yuboriladi."""
    if dst is message.bot:
        await dst.copy_message(peer, message.chat.id, message.message_id)
        return
    caption = message.caption or None
    kinds = (
        ("photo", lambda: message.photo[-1], dst.send_photo, "photo.jpg"),
        ("voice", lambda: message.voice, dst.send_voice, "voice.ogg"),
        ("video", lambda: message.video, dst.send_video, "video.mp4"),
        ("video_note", lambda: message.video_note, dst.send_video_note, "video_note.mp4"),
        ("audio", lambda: message.audio, dst.send_audio, "audio.mp3"),
        ("document", lambda: message.document, dst.send_document, "file"),
    )
    for attr, get, send, name in kinds:
        if getattr(message, attr):
            media = get()
            buf = await message.bot.download(media.file_id)
            filename = getattr(media, "file_name", None) or name
            kwargs = {} if attr == "video_note" else {"caption": caption}
            await send(peer, BufferedInputFile(buf.read(), filename=filename), **kwargs)
            return
    await dst.send_message(peer, "🖼 <i>(stiker)</i>")


def make_chat_router(side: str) -> Router:
    """side — shu bot kimniki: "customer" (asosiy bot) yoki "courier" (kuryer boti)."""
    peer_side = "customer" if side == "courier" else "courier"
    router = Router(name=f"chat-{side}")

    def menu(db_user=None):
        return courier_menu() if side == "courier" else main_menu(bool(db_user and db_user.phone))

    @router.callback_query(F.data.startswith("chat:"))
    async def chat_start(query: CallbackQuery, state: FSMContext):
        try:
            order_id = int(query.data.split(":")[1])
        except (IndexError, ValueError):
            await query.answer()
            return
        target = await cs.chat_open(order_id, query.from_user.id, side)
        if not target.ok:
            await query.answer(html.unescape(target.error), show_alert=True)
            return
        await state.set_state(ChatStates.active)
        await state.update_data(chat_order=order_id)
        await query.answer()
        who = "mijozga" if side == "courier" else "kuryerga"
        await query.message.answer(
            f"💬 <b>Buyurtma #{order_id}</b> bo'yicha chat ochildi.\n"
            f"Yozgan matningiz, lokatsiya, rasm yoki ovozli xabaringiz {who} darhol yetkaziladi.\n\n"
            f"Chiqish: <b>{texts.BTN_CHAT_CLOSE}</b>",
            reply_markup=chat_keyboard(),
        )

    @router.message(StateFilter(ChatStates.active), F.chat.type == ChatType.PRIVATE, F.text == texts.BTN_CHAT_CLOSE)
    async def chat_close(message: Message, state: FSMContext, db_user=None):
        await state.clear()
        await message.answer("💬 Chat yopildi.", reply_markup=menu(db_user))

    @router.message(StateFilter(ChatStates.active), F.chat.type == ChatType.PRIVATE, ~F.text.startswith("/"))
    async def chat_relay(message: Message, state: FSMContext, db_user=None):
        order_id = (await state.get_data()).get("chat_order")
        if not order_id:
            await state.clear()
            return
        if message.location:
            kind, text, lat, lng = "location", "", message.location.latitude, message.location.longitude
        elif message.text:
            kind, text, lat, lng = "text", message.text, None, None
        elif message.photo or message.voice or message.video_note or message.video or message.document or message.audio or message.sticker:
            kind, text, lat, lng = "media", message.caption or "", None, None
        else:
            await message.answer("❗ Matn, lokatsiya, rasm yoki ovozli xabar yuboring.")
            return

        relay = await cs.chat_record(order_id, message.from_user.id, side, kind=kind, text=text, lat=lat, lng=lng)
        target = relay.target
        if not target.ok:
            await state.clear()
            await message.answer(target.error, reply_markup=menu(db_user))
            return
        if relay.limited:
            await message.answer("⏳ Juda ko'p xabar. Bir daqiqadan keyin yozing.")
            return

        dst, peer = peers.bot_for(peer_side, message.bot), target.peer_chat_id
        if dst is None:  # ikkinchi bot tokeni sozlanmagan
            await message.answer(f"❗ Xabarni {target.peer_title}ga yetkazib bo'lmadi. Qo'ng'iroq qiling.")
            return
        try:
            if kind == "text":
                await dst.send_message(peer, f"{relay.header}\n{html.escape(text, quote=False)}", reply_markup=reply_button(order_id))
            elif kind == "location":
                await dst.send_message(peer, f"{relay.header}\n📍 Lokatsiya yubordi 👇", reply_markup=reply_button(order_id))
                await dst.send_location(peer, lat, lng)
            else:
                await dst.send_message(peer, relay.header, reply_markup=reply_button(order_id))
                await relay_media(message, dst, peer)
        except TelegramAPIError as e:
            log.info("Chat #%s: xabar yetkazilmadi: %s", order_id, e)
            await cs.mark_undelivered(order_id, message.from_user.id)
            await message.answer(f"❗ Xabarni {target.peer_title}ga yetkazib bo'lmadi (botni bloklagan bo'lishi mumkin). Qo'ng'iroq qiling.")
            return
        await message.answer(f"✓ {target.peer_title.capitalize()}ga yetkazildi")

    return router

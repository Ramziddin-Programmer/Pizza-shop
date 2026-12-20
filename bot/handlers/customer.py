"""
ASOSIY (mijoz) bot: /start, telefon ulashish, menyu (Web App), buyurtma holati, keshbek, AI tavsiya, kuryer bilan chat.
Kuryer funksiyalari bu yerda yo'q - ular alohida kuryer botida (bot/courier_bot.py). Kuryer bu botda oddiy mijoz.
"""
from aiogram import F, Router
from aiogram.enums import ChatType
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, KeyboardButton, Message, ReplyKeyboardMarkup

from bot import config, courier_services, services, texts
from bot.keyboards import main_menu, webapp_inline

router = Router(name="customer")
router.message.filter(F.chat.type == ChatType.PRIVATE)


SITE_LOGIN_DONE = "✅ Tayyor! Saytga qayting — siz avtomatik kirdingiz.\nBuyurtma holati haqidagi xabarlar shu botga keladi."


@router.message(CommandStart())
async def start(message: Message, state: FSMContext, command: CommandObject | None = None):
    await state.clear()  # ochiq chat / lokatsiya kutish rejimidan chiqish
    user = await services.register(message.from_user)
    args = (command.args or "") if command else ""
    if args.startswith(services.telegram_link.PREFIX):
        # Saytdagi "Telegram orqali kirish": raqam tasdiqlangan bo'lsa — darhol, aks holda raqamni ulashish so'raladi
        token = args[len(services.telegram_link.PREFIX):]
        if not await services.link_pending(token):
            await message.answer("⌛ Havola eskirgan. Saytda «Telegram orqali kirish» tugmasini qayta bosing.",
                                 reply_markup=main_menu(bool(user.phone)))
            return
        if await services.complete_site_login(token, user):
            await message.answer(SITE_LOGIN_DONE, reply_markup=main_menu(True))
            return
        await services.remember_site_login(message.from_user.id, token)
        keyboard = ReplyKeyboardMarkup(keyboard=[[KeyboardButton(text="📱 Raqamni ulashish", request_contact=True)]],
                                       resize_keyboard=True, one_time_keyboard=True)
        await message.answer("Saytga kirish uchun pastdagi <b>«📱 Raqamni ulashish»</b> tugmasini bosing.", reply_markup=keyboard)
        return
    site = await services.site_settings()
    text = texts.welcome(message.from_user.first_name or user.display_name, site.name, bool(user.phone), bool(config.webapp_url()))
    await message.answer(text, reply_markup=main_menu(bool(user.phone)))


@router.message(F.contact)
async def contact(message: Message):
    c = message.contact
    if c.user_id != message.from_user.id:
        await message.answer("❗ Iltimos, o'zingizning raqamingizni tugma orqali yuboring.")
        return
    try:
        user = await services.register(message.from_user, phone=c.phone_number)
    except services.TelegramAuthError as e:
        await message.answer(f"❗ {e}")
        return
    token = await services.pop_site_login(message.from_user.id)
    if token and await services.complete_site_login(token, user):
        await message.answer(SITE_LOGIN_DONE, reply_markup=main_menu(True))
        return
    await message.answer(
        f"✅ Rahmat! <b>{user.phone}</b> raqami profilingizga bog'landi.\n"
        "Endi saytdagi buyurtmalaringiz va keshbek ballaringiz shu yerda ko'rinadi.",
        reply_markup=main_menu(True),
    )


@router.message(Command("orders"))
@router.message(F.text == texts.BTN_ORDERS)
async def my_orders(message: Message):
    orders = await services.recent_orders(message.from_user.id)
    markup = None if orders else webapp_inline()
    chat_ids = await courier_services.customer_chat_orders(message.from_user.id)
    if chat_ids:  # faol buyurtmada kuryer bor — u bilan bot ichida yozishish
        markup = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text=f"💬 Kuryerga xabar yozish (#{n})", callback_data=f"chat:{n}")] for n in chat_ids
        ])
    await message.answer(texts.orders_list(orders), reply_markup=markup)


@router.message(Command("bonus"))
@router.message(F.text == texts.BTN_BONUS)
async def my_bonus(message: Message, db_user=None):
    user, txs, site = await services.bonus_info(message.from_user.id)
    await message.answer(texts.bonus(user, txs, site))


@router.message(Command("ai"))
@router.message(F.text == texts.BTN_AI)
async def ai_recommendation(message: Message):
    rec = await services.recommendation(message.from_user.id)
    await message.answer(texts.recommendation(rec), reply_markup=webapp_inline())


@router.message(Command("menu"))
@router.message(F.text == texts.BTN_MENU)
async def menu(message: Message):
    markup = webapp_inline()
    if markup is None:
        await message.answer("⚠️ Menyu (Web App) hali sozlanmagan. Administrator .env dagi WEBAPP_URL ni HTTPS manzilga o'zgartirishi kerak.")
        return
    await message.answer("🍕 Menyuni ochish uchun tugmani bosing:", reply_markup=markup)


@router.message()
async def fallback(message: Message, db_user=None):
    await message.answer(
        "Quyidagi tugmalardan birini tanlang 👇",
        reply_markup=main_menu(bool(db_user and db_user.phone)),
    )

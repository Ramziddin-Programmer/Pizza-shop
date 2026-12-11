"""
KURYER BOTI (bot/courier_bot.py) — kuryer saytga kirmasdan, to'liq Telegram'da ishlaydi.
Asosiy (mijoz) botidan butunlay alohida: boshqa token, boshqa menyu, mijozlar bu botda hech narsa qila olmaydi.

  /start                      → salomlashuv; ulanmagan bo'lsa — bosqichma-bosqich: avval LOGIN, keyin PAROL
                                 (parolli xabar darhol o'chiriladi). Tezkor yo'l: /login <login> <parol>. So'ng
  📱 Raqamni tasdiqlash        → Telegram tasdiqlagan raqam bazadagi kuryer raqamiga mos kelsa — kiradi;
                                 yangi qurilmadan kirilsa menejerga xabar ("🚫 Chiqarib yuborish" tugmasi bilan)
  /logout, 🚪 Chiqish (Logout)  → Offline va Telegram hisobdan uziladi
  /online /offline /orders /report — menyu tugmalarining buyruq ko'rinishi (BotFather command menu)

  🟢 Ishni boshlash (Online)  → bot lokatsiya so'raydi → koordinata saqlanadi → Online (buyurtmalar tushadi)
  🔴 Ishni tugatish (Offline) → yangi buyurtma biriktirilmaydi
  📦 Faol buyurtmalar         → biriktirilgan buyurtmalar kartochkasi (keyingi qadam tugmasi bilan)
  💬 Mijozga yozish           → faol buyurtma mijozi bilan chat (bot/handlers/chat.py), Telegramda bo'lmasa — telefon
  💰 Bugungi hisobot          → yetkazilganlar soni, naqd / karta, kassaga topshiriladigan naqd pul

  🌐 Til / Язык               → bot tili: o'zbekcha yoki ruscha (bot/courier_i18n.py)

Yangi buyurtma kartochkasida avval ✅ Qabul qilaman / ❌ Ololmayman (COURIER_ACCEPT_TIMEOUT_MINUTES ichida javob
bo'lmasa — keyingi kuryerga o'tadi), so'ng tugma ketma-ket almashadi: 📦 Oldim → 🛵 Yo'ldaman → 📍 Keldim →
✅ Yetkazib berildi (mijoz aytgan 4 xonali yetkazish kodi kiritiladi).
Har qadam bazadagi holatni o'zgartiradi, mijozga esa ASOSIY bot orqali darhol xabar ketadi.
Jonli lokatsiya (Live Location) yangilanishlari ham qabul qilinadi — GPS o'zi yangilanib turadi.
"""
import html
import logging
import time

from aiogram import F, Router
from aiogram.enums import ChatType
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandObject, CommandStart, Filter, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message, ReplyKeyboardRemove

from bot import courier_services as cs
from bot import texts
from bot.keyboards import courier_menu, inline, location_request, phone_request

log = logging.getLogger(__name__)
router = Router(name="courier")
router.message.filter(F.chat.type == ChatType.PRIVATE)

LOGIN_HELP = (
    "🔐 Kirish uchun menejer bergan <b>ishchi login va parolingiz</b> kerak.\n\n"
    "👤 <b>1-qadam:</b> loginingizni yuboring.\n"
    "🔑 <b>2-qadam:</b> parolingizni yuboring (xavfsizlik uchun xabar darhol o'chiriladi).\n\n"
    "Tezkor yo'l (bitta xabarda): <code>/login login parol</code>"
)
ASK_LOGIN = "👤 <b>Loginingizni</b> yuboring (menejer bergan ishchi login yoki telefon raqam):"
ASK_PASSWORD = "🔑 Endi <b>parolingizni</b> yuboring.\n🛡 Xabaringiz xavfsizlik uchun darhol o'chiriladi."


PENDING_SECONDS = 10 * 60  # login-parol to'g'ri kiritilgach, raqamni tasdiqlashga shuncha vaqt


class CourierStates(StatesGroup):
    awaiting_login = State()  # /start — login kutilmoqda
    awaiting_password = State()  # login olindi — parol kutilmoqda (data: login)
    awaiting_location = State()  # "🟢 Ishni boshlash" bosildi — lokatsiya kutilmoqda
    awaiting_phone = State()  # /login to'g'ri — "📱 Raqamni tasdiqlash" kutilmoqda (data: pending_courier)
    awaiting_code = State()  # "✅ Yetkazib berildi" — mijozning yetkazish kodi kutilmoqda (data: code_order, card_*)


class IsCourier(Filter):
    """Faqat /login bilan ulangan faol kuryer (db_user — bot/courier_bot.py → CourierMiddleware)."""

    async def __call__(self, event, db_user=None) -> bool:
        return bool(db_user and db_user.is_courier and db_user.is_active)


def menu_text(courier) -> str:
    return (
        f"🛵 Salom, <b>{html.escape(courier.display_name)}</b>! Siz <b>Kuryer</b> sifatida kirgansiz.\n\n"
        f"{texts.BTN_ONLINE} — ishni boshlash (lokatsiya yuborasiz)\n"
        f"{texts.BTN_OFFLINE} — ishni tugatish\n"
        f"{texts.BTN_COURIER_ORDERS} — sizga biriktirilgan buyurtmalar\n"
        f"{texts.BTN_CHAT_CUSTOMER} — mijoz bilan yozishish\n"
        f"{texts.BTN_REPORT} — yetkazmalar va kassaga topshiriladigan naqd pul\n"
        f"{texts.BTN_LANG} — bot tili\n"
        f"{texts.BTN_LOGOUT} — hisobdan chiqish"
    )


# ---------------------------------------------------------------- Kirish / chiqish

@router.message(CommandStart())
async def start(message: Message, state: FSMContext, db_user=None):
    await state.clear()
    if db_user and db_user.is_courier:
        await message.answer(menu_text(db_user), reply_markup=courier_menu())
        return
    await message.answer(
        f"👋 Assalomu alaykum, <b>{html.escape(message.from_user.first_name or '')}</b>!\n"
        "Bu — <b>kuryerlar uchun ishchi bot</b>. Bu yerga buyurtmalar keladi va ularni shu yerdan boshqarasiz.\n\n"
        + LOGIN_HELP,
        reply_markup=ReplyKeyboardRemove(),
    )
    await ask_login(message, state)


async def ask_login(message: Message, state: FSMContext):
    await state.set_state(CourierStates.awaiting_login)
    await message.answer(ASK_LOGIN, reply_markup=ReplyKeyboardRemove())


async def delete_secret(message: Message):
    """Parol chatda qolmasin — xabar darhol o'chiriladi."""
    try:
        await message.delete()
    except TelegramBadRequest as e:
        log.debug("Parolli xabar o'chirilmadi: %s", e)


MENU_BUTTONS = {texts.BTN_ONLINE, texts.BTN_OFFLINE, texts.BTN_COURIER_ORDERS, texts.BTN_CHAT_CUSTOMER,
                texts.BTN_REPORT, texts.BTN_LOGOUT}


@router.message(StateFilter(CourierStates.awaiting_login), F.text, ~F.text.startswith("/"))
async def login_step(message: Message, state: FSMContext):
    text = message.text.strip()
    if text in MENU_BUTTONS:
        await message.answer("⛔ Bu bot faqat kuryerlar uchun — avval tizimga kiring.\n\n" + ASK_LOGIN,
                             reply_markup=ReplyKeyboardRemove())
        return
    await state.set_state(CourierStates.awaiting_password)
    await state.update_data(login=text[:254])
    await message.answer(ASK_PASSWORD, reply_markup=ReplyKeyboardRemove())


@router.message(StateFilter(CourierStates.awaiting_password), F.text, ~F.text.startswith("/"))
async def password_step(message: Message, state: FSMContext):
    await delete_secret(message)
    login_value = (await state.get_data()).get("login", "")
    await check_credentials(message, state, login_value, message.text.strip())


@router.message(Command("login"))
async def login(message: Message, command: CommandObject, state: FSMContext):
    await delete_secret(message)
    parts = (command.args or "").split()
    if len(parts) != 2:
        await message.answer(LOGIN_HELP, reply_markup=ReplyKeyboardRemove())
        await ask_login(message, state)
        return
    await check_credentials(message, state, parts[0], parts[1])


async def check_credentials(message: Message, state: FSMContext, login_value: str, password: str):
    try:
        courier = await cs.verify_credentials(message.from_user, login_value, password)
    except cs.StaffLinkError as e:
        await state.clear()
        await message.answer(str(e), reply_markup=ReplyKeyboardRemove())
        if "urinish" not in str(e) and "faqat kuryerlar" not in str(e):
            await ask_login(message, state)
        return
    # Qo'shimcha himoya: Telegram tasdiqlagan raqam bazadagi kuryer raqamiga mos kelishi kerak
    await state.set_state(CourierStates.awaiting_phone)
    await state.update_data(pending_courier=courier.pk, pending_at=time.time())
    await message.answer(
        "🔑 Login va parol to'g'ri.\n\n"
        f"📱 Endi pastdagi <b>{texts.BTN_CONFIRM_PHONE}</b> tugmasini bosing — Telegram raqamingiz "
        "kuryer hisobingizdagi raqam bilan solishtiriladi.",
        reply_markup=phone_request(),
    )


@router.message(StateFilter(CourierStates.awaiting_phone), F.contact)
async def login_phone(message: Message, state: FSMContext):
    data = await state.get_data()
    if time.time() - data.get("pending_at", 0) > PENDING_SECONDS:
        await state.clear()
        await message.answer("⏳ Vaqt tugadi. Qaytadan kiring.", reply_markup=ReplyKeyboardRemove())
        await ask_login(message, state)
        return
    c = message.contact
    try:
        res = await cs.confirm_phone(message.from_user, data.get("pending_courier"), c.user_id, c.phone_number)
    except cs.StaffLinkError as e:
        await state.clear()
        await message.answer(str(e), reply_markup=ReplyKeyboardRemove())
        await ask_login(message, state)
        return
    await state.clear()
    await message.answer("✅ <b>Muvaffaqiyatli kirdingiz!</b>\n\n" + menu_text(res.courier), reply_markup=courier_menu())


@router.message(StateFilter(CourierStates.awaiting_phone))
async def login_phone_other(message: Message, state: FSMContext):
    if message.text == texts.BTN_BACK:
        await message.answer("Bekor qilindi.", reply_markup=ReplyKeyboardRemove())
        await ask_login(message, state)
        return
    await message.answer(f"📱 Raqamni yozmang — <b>{texts.BTN_CONFIRM_PHONE}</b> tugmasini bosing.", reply_markup=phone_request())


@router.message(Command("logout"))
@router.message(F.text == texts.BTN_LOGOUT)
async def logout(message: Message, state: FSMContext):
    await state.clear()
    if await cs.logout_courier(message.from_user.id):
        await message.answer("👋 Hisobdan chiqdingiz. Siz Offline'siz.\n\nQayta kirish uchun /start bosing.",
                             reply_markup=ReplyKeyboardRemove())
    else:
        await message.answer(LOGIN_HELP, reply_markup=ReplyKeyboardRemove())
        await ask_login(message, state)


# ---------------------------------------------------------------- Online / Offline

@router.message(IsCourier(), F.text == texts.BTN_ONLINE)
@router.message(IsCourier(), Command("online"))
async def online_start(message: Message, state: FSMContext):
    error = await cs.check_can_go_online(message.from_user.id)
    if error:
        await message.answer(error, reply_markup=courier_menu())
        return
    await state.set_state(CourierStates.awaiting_location)
    await message.answer(
        f"📍 Ishni boshlash uchun joriy joylashuvingizni yuboring — pastdagi <b>{texts.BTN_SEND_LOCATION}</b> tugmasini bosing.\n\n"
        + texts.LIVE_LOCATION_HINT,
        reply_markup=location_request(),
    )


@router.message(IsCourier(), StateFilter(CourierStates.awaiting_location), F.text == texts.BTN_BACK)
async def online_cancel(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("Bekor qilindi.", reply_markup=courier_menu())


@router.message(IsCourier(), F.location)
async def courier_location(message: Message, state: FSMContext):
    """Oddiy lokatsiya (tugma) yoki jonli lokatsiyaning birinchi xabari."""
    loc = message.location
    go_online = await state.get_state() == CourierStates.awaiting_location.state
    res = await cs.save_location(
        message.from_user.id, loc.latitude, loc.longitude,
        accuracy=loc.horizontal_accuracy, heading=loc.heading, go_online=go_online,
        live_period=loc.live_period, sent_at=message.date,
    )
    if not res["ok"]:
        await message.answer(res["error"], reply_markup=courier_menu())
        return
    await state.clear()
    live = bool(loc.live_period)
    if go_online and not res["was_online"]:
        text = "🟢 <b>Siz Online'siz!</b> Yangi buyurtmalar shu yerga keladi.\n\n" + (
            "📡 Jonli lokatsiya ulandi — koordinatangiz avtomatik yangilanadi." if live else texts.LIVE_LOCATION_HINT
        )
    elif live:
        text = "📡 Jonli lokatsiya ulandi — koordinatangiz avtomatik yangilanadi."
    else:
        text = "📍 Joylashuvingiz yangilandi." + ("" if res["online"] else f"\nIshni boshlash uchun: {texts.BTN_ONLINE}")
    await message.answer(text, reply_markup=courier_menu())


@router.edited_message(F.location)
async def live_location_update(message: Message):
    """Jonli lokatsiya: Telegram har necha soniyada xabarni tahrirlaydi — koordinatani jim yangilaymiz."""
    if message.chat.type != ChatType.PRIVATE or message.from_user is None:
        return
    loc = message.location
    await cs.save_location(message.from_user.id, loc.latitude, loc.longitude, accuracy=loc.horizontal_accuracy,
                           heading=loc.heading, live_period=loc.live_period, sent_at=message.date)


@router.message(IsCourier(), F.text == texts.BTN_OFFLINE)
@router.message(IsCourier(), Command("offline"))
async def offline(message: Message, state: FSMContext):
    await state.clear()
    await message.answer(await cs.go_offline(message.from_user.id), reply_markup=courier_menu())


# ---------------------------------------------------------------- Buyurtmalar, mijoz bilan aloqa, hisobot

@router.message(IsCourier(), F.text == texts.BTN_COURIER_ORDERS)
@router.message(IsCourier(), Command("orders"))
async def my_orders(message: Message):
    cards = await cs.active_cards(message.from_user.id)
    if not cards:
        await message.answer("📭 Hozircha sizga biriktirilgan faol buyurtma yo'q.", reply_markup=courier_menu())
        return
    await message.answer(f"📦 Faol buyurtmalar: <b>{len(cards)} ta</b>", reply_markup=courier_menu())
    for card in cards:
        sent = await message.answer(card.text, reply_markup=inline(card.keyboard))
        await cs.remember_card(card.order_id, message.chat.id, sent)
        if card.lat is not None:
            sent = await message.answer_location(card.lat, card.lng)
            await cs.remember_card(card.order_id, message.chat.id, sent)


@router.message(IsCourier(), F.text == texts.BTN_CHAT_CUSTOMER)
async def write_to_customer(message: Message):
    contacts = await cs.courier_contacts(message.from_user.id)
    if not contacts:
        await message.answer("📭 Yetkazilayotgan faol buyurtma yo'q — yozishadigan mijoz yo'q.", reply_markup=courier_menu())
        return
    buttons = [[InlineKeyboardButton(text=f"💬 #{c.order_id} · {c.name}"[:60], callback_data=f"chat:{c.order_id}")]
               for c in contacts if c.can_chat]
    lines = ["💬 <b>Qaysi mijozga yozasiz?</b>"]
    offline = [c for c in contacts if not c.can_chat]
    if offline:
        lines += ["", "📵 Telegramda emas — qo'ng'iroq qiling:"]
        lines += [f"#{c.order_id} · {html.escape(c.name)} · <code>{html.escape(c.phone)}</code>" for c in offline]
    await message.answer("\n".join(lines), reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons) if buttons else courier_menu())


@router.message(IsCourier(), F.text == texts.BTN_REPORT)
@router.message(IsCourier(), Command("report"))
async def report(message: Message):
    await message.answer(await cs.today_report(message.from_user.id), reply_markup=courier_menu())


# ---------------------------------------------------------------- Buyurtma qadamlari (inline tugmalar)

@router.callback_query(F.data.startswith("cour:"))
async def courier_step(query: CallbackQuery, state: FSMContext):
    """cour:<order_id>:<picked|go|arrived|delivered> → holat + kartochka yangilanadi (keyingi tugma)."""
    try:
        _, order_id, action = query.data.split(":")
        order_id = int(order_id)
    except ValueError:
        await query.answer()
        return
    if action not in texts_steps() and action not in ("accept", "decline"):
        await query.answer()
        return
    if action == "delivered" and await cs.needs_delivery_code(query.from_user.id, order_id):
        # Avval mijozdan 4 xonali kod — buyurtma haqiqatan qo'liga tegganini tasdiqlaydi
        await state.set_state(CourierStates.awaiting_code)
        await state.update_data(code_order=order_id, card_chat=query.message.chat.id if query.message else None,
                                card_msg=query.message.message_id if query.message else None)
        await query.answer()
        await query.message.answer(ASK_CODE.format(id=order_id), reply_markup=back_menu())
        return
    res = await cs.courier_step(query.from_user.id, order_id, action)
    await query.answer(res.alert, show_alert=res.error)
    await _update_card(query.bot, query.message.chat.id if query.message else None,
                       query.message.message_id if query.message else None, res)
    if action == "delivered" and not res.error:
        data = await state.get_data()
        if data.get("chat_order") == order_id:  # shu buyurtma bo'yicha chat ochiq edi — yopamiz
            await state.clear()
            await query.message.answer("💬 Mijoz bilan chat yopildi.", reply_markup=courier_menu())


ASK_CODE = ("🔑 Buyurtma <b>#{id}</b>: mijozdan <b>4 xonali yetkazish kodini</b> so'rang va shu yerga yozing.\n"
            "Kod mijozning Telegram xabarida va buyurtmani kuzatish sahifasida ko'rinadi.")


def back_menu():
    from aiogram.types import KeyboardButton, ReplyKeyboardMarkup

    return ReplyKeyboardMarkup(keyboard=[[KeyboardButton(text=texts.BTN_BACK)]], resize_keyboard=True)


async def _update_card(bot, chat_id, message_id, res) -> None:
    if res.card is None or not chat_id or not message_id:
        return
    try:
        await bot.edit_message_text(res.card.text, chat_id=chat_id, message_id=message_id,
                                    reply_markup=inline(res.card.keyboard))
    except TelegramBadRequest as e:  # "message is not modified" / juda eski xabar
        log.debug("Kartochka yangilanmadi: %s", e)


@router.message(IsCourier(), StateFilter(CourierStates.awaiting_code), F.text == texts.BTN_BACK)
async def code_cancel(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("Bekor qilindi.", reply_markup=courier_menu())


@router.message(IsCourier(), StateFilter(CourierStates.awaiting_code), F.text)
async def code_entered(message: Message, state: FSMContext):
    data = await state.get_data()
    order_id = data.get("code_order")
    res = await cs.courier_step(message.from_user.id, order_id, "delivered", code=message.text)
    if res.retry:
        # Noto'g'ri kod — yana so'raymiz (qolgan urinishlar soni xabarda)
        await message.answer(res.alert, reply_markup=back_menu())
        return
    await state.clear()
    await message.answer(res.alert, reply_markup=courier_menu())
    await _update_card(message.bot, data.get("card_chat"), data.get("card_msg"), res)


# ---------------------------------------------------------------- Bot tili

@router.message(IsCourier(), F.text == texts.BTN_LANG)
@router.message(IsCourier(), Command("lang"))
async def choose_language(message: Message):
    await message.answer("🌐 Tilni tanlang / Выберите язык:", reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="🇺🇿 O'zbekcha", callback_data="clang:uz"),
        InlineKeyboardButton(text="🇷🇺 Русский", callback_data="clang:ru"),
    ]]))


@router.callback_query(F.data.startswith("clang:"))
async def set_language(query: CallbackQuery):
    lang = query.data.split(":", 1)[1]
    if not await cs.set_language(query.from_user.id, lang):
        await query.answer()
        return
    await query.answer()
    await query.message.answer("✅ Til o'zgartirildi.", reply_markup=courier_menu())


def texts_steps():
    from apps.notifications.telegram import COURIER_STEP_BUTTONS

    return COURIER_STEP_BUTTONS


# ---------------------------------------------------------------- Begonalar va boshqa xabarlar

@router.message()
async def fallback(message: Message, state: FSMContext, db_user=None):
    if db_user and db_user.is_courier:
        await message.answer("Quyidagi tugmalardan birini tanlang 👇", reply_markup=courier_menu())
    else:
        await message.answer("⛔ Bu bot faqat kuryerlar uchun.\n\n" + LOGIN_HELP, reply_markup=ReplyKeyboardRemove())
        await ask_login(message, state)

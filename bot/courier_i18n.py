"""
Kuryer boti tili: o'zbekcha (asl matn) yoki ruscha (User.language == "ru"; kuryer "🌐 Til / Язык" bilan tanlaydi).

Bot matnlari kodda o'zbekcha yozilgan. Ruscha kuryerga ketayotgan HAR BIR xabar (aiogram orqali ham, saytdan
apps.notifications.telegram.call(..., bot="courier") orqali ham) shu yerda tarjima qilinadi:
  - RU — o'zbekcha ibora → ruscha (uzunlari birinchi almashtiriladi, mijoz yozgan matnga tegmasligi uchun iboralar
    yetarlicha uzun va o'ziga xos);
  - RU_PATTERNS — son bilan keladigan qismlar ("12 000 so'm", "1 soat 5 daqiqa").
Ruscha menyu tugmasi bosilganda kelgan matn asl (o'zbekcha) tugma matniga qaytariladi — handlerlar o'zgarmaydi.
Django gettext matnlari (xatolar) esa kuryer tilida faollashtirilgan holda chiqadi (bot/courier_bot.py).
"""
import re
import time
from contextvars import ContextVar

from bot import texts

RU = {
    # ---- Menyu tugmalari
    texts.BTN_ONLINE: "🟢 Начать работу (Online)",
    texts.BTN_OFFLINE: "🔴 Закончить работу (Offline)",
    texts.BTN_COURIER_ORDERS: "📦 Мои активные заказы",
    texts.BTN_CHAT_CUSTOMER: "💬 Написать клиенту",
    texts.BTN_REPORT: "💰 Отчёт за сегодня",
    texts.BTN_LOGOUT: "🚪 Выйти (Logout)",
    texts.BTN_SEND_LOCATION: "📍 Отправить геопозицию",
    texts.BTN_BACK: "↩️ Назад",
    texts.BTN_CHAT_CLOSE: "❌ Закрыть чат",
    texts.BTN_CHAT_LOCATION: "📍 Отправить мою геопозицию",
    texts.BTN_CONFIRM_PHONE: "📱 Подтвердить номер",
    "Kuryer menyusi 👇": "Меню курьера 👇",
    "Xabar yozing…": "Напишите сообщение…",
    # ---- Buyurtma kartochkasi (apps/notifications/telegram.py)
    "📦 Oldim": "📦 Забрал",
    "🛵 Yo'ldaman": "🛵 В пути",
    "📍 Keldim": "📍 На месте",
    "✅ Yetkazib berildi": "✅ Доставлен",
    "✅ Qabul qilaman": "✅ Принимаю",
    "❌ Ololmayman": "❌ Не могу",
    "🧭 Yandex yo'nalish": "🧭 Маршрут Yandex",
    "🧭 Google yo'nalish": "🧭 Маршрут Google",
    "💬 Mijozga xabar yozish": "💬 Написать клиенту",
    "💬 Javob yozish": "💬 Ответить",
    "tayyor — olib keting!": "готов — заберите!",
    "Sizga buyurtma": "Вам назначен заказ",
    "biriktirildi</b>": "</b>",
    "📦 <b>Buyurtma #": "📦 <b>Заказ #",
    "📞 Mijoz telefoni:": "📞 Телефон клиента:",
    "🗺 Lokatsiya:": "🗺 Локация:",
    "naqd — pulni oling": "наличные — получите оплату",
    "to'langan": "оплачен",
    "💳 To'lov turi:": "💳 Способ оплаты:",
    "Naqd pul": "Наличные",
    "🔑 Topshirishda mijozdan 4 xonali kodni so'rang": "🔑 При передаче спросите у клиента 4-значный код",
    "📲 Kuryer paneli:": "📲 Панель курьера:",
    "<b>Qabul qilasizmi?</b>": "<b>Принимаете заказ?</b>",
    "daqiqa ichida javob bermasangiz, buyurtma boshqa kuryerga o'tadi.":
        "мин. без ответа — заказ перейдёт другому курьеру.",
    "📍 <b>Manzildasiz</b> — buyurtmani topshiring": "📍 <b>Вы на месте</b> — передайте заказ",
    "🛵 <b>Yo'ldasiz</b>": "🛵 <b>Вы в пути</b>",
    "📦 <b>Buyurtma sizda</b> — yo'lga chiqing": "📦 <b>Заказ у вас</b> — отправляйтесь",
    "✅ <b>Yetkazib berildi</b> — rahmat!": "✅ <b>Доставлен</b> — спасибо!",
    "❌ <b>Buyurtma bekor qilindi</b>": "❌ <b>Заказ отменён</b>",
    "⏳ Holat:": "⏳ Статус:",
    "Qabul qilindi": "Принят",
    "Tayyorlanmoqda": "Готовится",
    "Yo'lda": "В пути",
    # ---- Kartochka tozalanganda / xizmat xabarlari
    "yetkazildi. Rahmat!": "доставлен. Спасибо!",
    "bekor qilindi.": "отменён.",
    "boshqa kuryerga o'tkazildi.": "передан другому курьеру.",
    " dan voz kechdingiz.": " — вы отказались.",
    " ni vaqtida qabul qilmadingiz — u boshqa kuryerga berildi.": " не был принят вовремя — он передан другому курьеру.",
    "↪️ Buyurtma #": "↪️ Заказ #",
    "↩️ Buyurtma #": "↩️ Заказ #",
    "⏱ Buyurtma #": "⏱ Заказ #",
    "✅ Buyurtma #": "✅ Заказ #",
    "❌ Buyurtma #": "❌ Заказ #",
    "📡 Lokatsiyangiz uzoq vaqt yangilanmadi — siz <b>Offline</b> qilindingiz, yangi buyurtmalar kelmaydi.":
        "📡 Геопозиция давно не обновлялась — вы переведены в <b>Offline</b>, новые заказы не поступят.",
    "Ishni davom ettirish uchun «🟢 Online» ni bosing.": "Чтобы продолжить работу, нажмите «🟢 Online».",
    "📡 Jonli lokatsiyangiz": "📡 Трансляция геопозиции закончится через",
    "daqiqadan keyin tugaydi. Davom ettirish uchun 📎 → Lokatsiya → «Jonli lokatsiyani ulashish» ni qayta yuboring.":
        "мин. Чтобы продолжить, снова отправьте 📎 → Геопозиция → «Транслировать геопозицию».",
    # ---- Qadamlar (alert)
    "✅ Qabul qildingiz — buyurtmani filialdan olib keting": "✅ Принято — заберите заказ в филиале",
    "📦 Olindi — mijozga xabar berildi": "📦 Забрали — клиент уведомлён",
    "🛵 Yo'ldasiz — mijozga xabar berildi": "🛵 Вы в пути — клиент уведомлён",
    "📍 Mijozga «kuryer keldi» xabari yuborildi": "📍 Клиенту отправлено «курьер на месте»",
    "✅ Yetkazib berildi. Rahmat!": "✅ Доставлено. Спасибо!",
    "↩️ Buyurtma boshqa kuryerga o'tkazildi.": "↩️ Заказ передан другому курьеру.",
    "⛔ Bu buyurtma sizga biriktirilmagan.": "⛔ Этот заказ не назначен вам.",
    "🔑 Buyurtma <b>#": "🔑 Заказ <b>#",
    "</b>: mijozdan <b>4 xonali yetkazish kodini</b> so'rang va shu yerga yozing.":
        "</b>: спросите у клиента <b>4-значный код доставки</b> и отправьте его сюда.",
    "Kod mijozning Telegram xabarida va buyurtmani kuzatish sahifasida ko'rinadi.":
        "Код есть у клиента в Telegram и на странице отслеживания заказа.",
    # ---- Kirish
    "🔐 Kirish uchun menejer bergan <b>ishchi login va parolingiz</b> kerak.":
        "🔐 Для входа нужны <b>рабочие логин и пароль</b>, выданные менеджером.",
    "👤 <b>1-qadam:</b> loginingizni yuboring.": "👤 <b>Шаг 1:</b> отправьте логин.",
    "🔑 <b>2-qadam:</b> parolingizni yuboring (xavfsizlik uchun xabar darhol o'chiriladi).":
        "🔑 <b>Шаг 2:</b> отправьте пароль (сообщение сразу удалится для безопасности).",
    "Tezkor yo'l (bitta xabarda):": "Быстрый способ (одним сообщением):",
    "👤 <b>Loginingizni</b> yuboring (menejer bergan ishchi login yoki telefon raqam):":
        "👤 Отправьте <b>логин</b> (рабочий логин от менеджера или номер телефона):",
    "🔑 Endi <b>parolingizni</b> yuboring.": "🔑 Теперь отправьте <b>пароль</b>.",
    "🛡 Xabaringiz xavfsizlik uchun darhol o'chiriladi.": "🛡 Сообщение сразу удалится для безопасности.",
    "⛔ Login yoki parol noto'g'ri.": "⛔ Неверный логин или пароль.",
    "⏳ Juda ko'p urinish. 15 daqiqadan keyin qayta urinib ko'ring.": "⏳ Слишком много попыток. Повторите через 15 минут.",
    "🔑 Login va parol to'g'ri.": "🔑 Логин и пароль верны.",
    "📱 Endi pastdagi": "📱 Теперь нажмите кнопку",
    "tugmasini bosing — Telegram raqamingiz kuryer hisobingizdagi raqam bilan solishtiriladi.":
        "— номер Telegram сверят с номером в вашем профиле курьера.",
    "⏳ Vaqt tugadi. Qaytadan kiring.": "⏳ Время вышло. Войдите заново.",
    "✅ <b>Muvaffaqiyatli kirdingiz!</b>": "✅ <b>Вы вошли!</b>",
    "📱 Raqamni yozmang —": "📱 Не вводите номер —",
    "📵 Bu Telegram raqami sizning kuryer hisobingizdagi raqamga mos kelmadi.":
        "📵 Номер Telegram не совпадает с номером в профиле курьера.",
    "Menejeringizga murojaat qiling — u saytda raqamingizni to'g'rilab beradi.":
        "Обратитесь к менеджеру — он исправит номер на сайте.",
    "❗ Faqat o'zingizning raqamingizni tugma orqali yuboring.": "❗ Отправьте только свой номер через кнопку.",
    "👋 Hisobdan chiqdingiz. Siz Offline'siz.": "👋 Вы вышли из аккаунта. Вы Offline.",
    "Qayta kirish uchun /start bosing.": "Чтобы войти снова, нажмите /start.",
    "👋 Assalomu alaykum,": "👋 Здравствуйте,",
    "Bu — <b>kuryerlar uchun ishchi bot</b>. Bu yerga buyurtmalar keladi va ularni shu yerdan boshqarasiz.":
        "Это — <b>рабочий бот для курьеров</b>. Сюда приходят заказы, и вы управляете ими отсюда.",
    "⛔ Bu bot faqat kuryerlar uchun — avval tizimga kiring.": "⛔ Бот только для курьеров — сначала войдите.",
    "⛔ Bu bot faqat kuryerlar uchun.": "⛔ Бот только для курьеров.",
    "⛔ Siz kuryer sifatida ulanmagansiz.": "⛔ Вы не вошли как курьер.",
    # ---- Menyu matni
    "🛵 Salom,": "🛵 Привет,",
    "! Siz <b>Kuryer</b> sifatida kirgansiz.": "! Вы вошли как <b>Курьер</b>.",
    "— ishni boshlash (lokatsiya yuborasiz)": "— начать работу (отправите геопозицию)",
    "— ishni tugatish": "— закончить работу",
    "— sizga biriktirilgan buyurtmalar": "— назначенные вам заказы",
    "— mijoz bilan yozishish": "— переписка с клиентом",
    "— yetkazmalar va kassaga topshiriladigan naqd pul": "— доставки и наличные для сдачи в кассу",
    "— bot tili": "— язык бота",
    "— hisobdan chiqish": "— выйти из аккаунта",
    "Quyidagi tugmalardan birini tanlang 👇": "Выберите одну из кнопок ниже 👇",
    "Bekor qilindi.": "Отменено.",
    "✅ Til o'zgartirildi.": "✅ Язык изменён.",
    # ---- Online / Offline / lokatsiya
    "📍 Ishni boshlash uchun joriy joylashuvingizni yuboring — pastdagi":
        "📍 Чтобы начать работу, отправьте текущую геопозицию — нажмите кнопку",
    "tugmasini bosing.": "ниже.",
    "💡 Buyurtmalar avtomatik tushib turishi uchun <b>jonli lokatsiya</b> ulashing:":
        "💡 Чтобы заказы приходили автоматически, включите <b>трансляцию геопозиции</b>:",
    "📎 → <b>Joylashuv</b> → <b>Jonli joylashuvni ulashish</b> (8 soat). Koordinatangiz o'zi yangilanib turadi.":
        "📎 → <b>Геопозиция</b> → <b>Транслировать геопозицию</b> (8 часов). Координаты будут обновляться сами.",
    "🟢 <b>Siz Online'siz!</b> Yangi buyurtmalar shu yerga keladi.": "🟢 <b>Вы Online!</b> Новые заказы будут приходить сюда.",
    "📡 Jonli lokatsiya ulandi — koordinatangiz avtomatik yangilanadi.":
        "📡 Трансляция геопозиции подключена — координаты обновляются автоматически.",
    "📍 Joylashuvingiz yangilandi.": "📍 Геопозиция обновлена.",
    "Ishni boshlash uchun:": "Чтобы начать работу:",
    "❗ Siz filialga biriktirilmagansiz. Menejeringizga murojaat qiling.":
        "❗ Вы не прикреплены к филиалу. Обратитесь к менеджеру.",
    "❗ Noto'g'ri koordinata.": "❗ Неверные координаты.",
    "🔴 Siz allaqachon Offline'siz.": "🔴 Вы уже Offline.",
    "🔴 <b>Ish tugadi.</b> Yangi buyurtmalar biriktirilmaydi. Dam oling! 👋":
        "🔴 <b>Работа завершена.</b> Новые заказы не назначаются. Отдыхайте! 👋",
    "❗ Sizda hali": "❗ У вас ещё",
    "ta faol buyurtma bor — ularni yetkazib bering.": "активн. заказ(ов) — доставьте их.",
    # ---- Buyurtmalar, hisobot, smena
    "📭 Hozircha sizga biriktirilgan faol buyurtma yo'q.": "📭 Пока нет назначенных вам активных заказов.",
    "📦 Faol buyurtmalar:": "📦 Активные заказы:",
    "📭 Yetkazilayotgan faol buyurtma yo'q — yozishadigan mijoz yo'q.": "📭 Нет активных доставок — писать некому.",
    "💬 <b>Qaysi mijozga yozasiz?</b>": "💬 <b>Какому клиенту написать?</b>",
    "📵 Telegramda emas — qo'ng'iroq qiling:": "📵 Не в Telegram — позвоните:",
    "💰 <b>Bugungi hisobot</b>": "💰 <b>Отчёт за сегодня</b>",
    "✅ Yetkazilgan buyurtmalar:": "✅ Доставлено заказов:",
    "🧾 Buyurtmalar summasi:": "🧾 Сумма заказов:",
    "💵 Naqd:": "💵 Наличные:",
    "💳 Karta / onlayn:": "💳 Карта / онлайн:",
    "🛵 Yetkazish to'lovlari:": "🛵 Оплата за доставку:",
    "🎁 Choychaqa:": "🎁 Чаевые:",
    "🏦 Kassaga topshirilishi kerak:": "🏦 Сдать в кассу:",
    "🟢 Holat: <b>Online</b>": "🟢 Статус: <b>Online</b>",
    "🔴 Holat: <b>Offline</b>": "🔴 Статус: <b>Offline</b>",
    "🧾 <b>Smena yakuni</b>": "🧾 <b>Итоги смены</b>",
    "⏱ Davomiyligi:": "⏱ Длительность:",
    "✅ Yetkazildi:": "✅ Доставлено:",
    # ---- Chat
    "💬 Mijoz bilan chat yopildi.": "💬 Чат с клиентом закрыт.",
    "💬 Chat yopildi.": "💬 Чат закрыт.",
    "💬 <b>Buyurtma #": "💬 <b>Заказ #",
    "</b> bo'yicha chat ochildi.": "</b>: чат открыт.",
    "Yozgan matningiz, lokatsiya, rasm yoki ovozli xabaringiz": "Ваш текст, геопозиция, фото или голосовое сообщение",
    "darhol yetkaziladi.": "будут доставлены сразу.",
    "Chiqish:": "Выход:",
    "⏳ Juda ko'p xabar. Bir daqiqadan keyin yozing.": "⏳ Слишком много сообщений. Напишите через минуту.",
    "❗ Matn, lokatsiya, rasm yoki ovozli xabar yuboring.": "❗ Отправьте текст, геопозицию, фото или голосовое.",
    "👤 <b>Mijozdan xabar</b> (buyurtma #": "👤 <b>Сообщение от клиента</b> (заказ #",
    "⛔ Bu buyurtma bo'yicha chat sizga tegishli emas.": "⛔ Этот чат не относится к вам.",
    "yakunlangan — chat yopildi.": "завершён — чат закрыт.",
    "🔒 Buyurtma #": "🔒 Заказ #",
    "Telegram botga ulanmagan.": "не подключён к Telegram-боту.",
    "Qo'ng'iroq qiling:": "Позвоните:",
    "📍 Lokatsiya yubordi 👇": "📍 Отправил(а) геопозицию 👇",
    "ga yetkazib bo'lmadi (botni bloklagan bo'lishi mumkin). Qo'ng'iroq qiling.":
        ": не удалось доставить (возможно, бот заблокирован). Позвоните.",
    "ga yetkazib bo'lmadi. Qo'ng'iroq qiling.": ": не удалось доставить. Позвоните.",
    "❗ Xabarni": "❗ Сообщение",
    "⚠️ Xatolik yuz berdi, birozdan keyin qayta urinib ko'ring.": "⚠️ Произошла ошибка, попробуйте чуть позже.",
}

RU_PATTERNS = [
    (re.compile(r"(\d+) soat (\d+) daqiqa"), r"\1 ч \2 мин"),
    (re.compile(r"(\d[\d ]*) so'm"), r"\1 сум"),
    (re.compile(r"(\d+) ta buyurtma"), r"\1 заказ(ов)"),
    (re.compile(r"<b>(\d+) ta</b>"), r"<b>\1</b>"),
]

_ORDERED = sorted(RU.items(), key=lambda kv: len(kv[0]), reverse=True)
_REVERSE = {ru: uz for uz, ru in RU.items()}


def translate(text, lang: str):
    if lang != "ru" or not isinstance(text, str) or not text:
        return text
    for uz, ru in _ORDERED:
        if uz in text:
            text = text.replace(uz, ru)
    for pattern, repl in RU_PATTERNS:
        text = pattern.sub(repl, text)
    return text


def to_source(text: str | None) -> str | None:
    """Ruscha tugma matni → asl (o'zbekcha) tugma matni (handler filtrlari uchun)."""
    return _REVERSE.get(text, text) if text else text


def translate_markup(markup: dict, lang: str) -> dict:
    out = dict(markup)
    for key in ("inline_keyboard", "keyboard"):
        if key in out:
            out[key] = [[{**b, "text": translate(b.get("text"), lang)} if isinstance(b, dict) else translate(b, lang)
                         for b in row] for row in out[key]]
    if "input_field_placeholder" in out:
        out["input_field_placeholder"] = translate(out["input_field_placeholder"], lang)
    return out


def translate_payload(payload: dict, lang: str) -> dict:
    """Bot API so'rovi (dict) → kuryer tilida."""
    if lang != "ru":
        return payload
    out = dict(payload)
    for key in ("text", "caption"):
        if key in out:
            out[key] = translate(out[key], lang)
    if isinstance(out.get("reply_markup"), dict):
        out["reply_markup"] = translate_markup(out["reply_markup"], lang)
    return out


def translate_method(method, lang: str) -> None:
    """aiogram so'rov obyekti (SendMessage, EditMessageText, AnswerCallbackQuery...) — joyida tarjima."""
    for key in ("text", "caption"):
        value = getattr(method, key, None)
        if isinstance(value, str):
            setattr(method, key, translate(value, lang))
    markup = getattr(method, "reply_markup", None)
    if markup is not None and hasattr(markup, "model_dump"):
        data = markup.model_dump(exclude_none=True)
        method.reply_markup = type(markup).model_validate(translate_markup(data, lang))


# Hozirgi hodisa kuryerining tili (chat_id bo'lmagan so'rovlar uchun — masalan, callback alert)
CURRENT_LANG: ContextVar[str] = ContextVar("courier_lang", default="uz")

# ---------------------------------------------------------------- Kuryer tili (chat_id → til), 60 soniya kesh

_CACHE: dict[int, tuple[str, float]] = {}
TTL = 60


def courier_lang(chat_id) -> str:
    from apps.accounts.models import User

    try:
        chat_id = int(chat_id)
    except (TypeError, ValueError):
        return "uz"
    hit = _CACHE.get(chat_id)
    if hit and time.monotonic() - hit[1] < TTL:
        return hit[0]
    lang = User.objects.filter(courier_tg_id=chat_id).values_list("language", flat=True).first() or "uz"
    lang = "ru" if lang == "ru" else "uz"
    _CACHE[chat_id] = (lang, time.monotonic())
    return lang


def forget(chat_id) -> None:
    _CACHE.pop(int(chat_id), None)


def remember(chat_id, lang: str) -> None:
    _CACHE[int(chat_id)] = ("ru" if lang == "ru" else "uz", time.monotonic())

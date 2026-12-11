"""
KURYER BOTI — asosiy (mijoz) botidan alohida Telegram bot, bitta Django loyihasi va umumiy baza bilan ishlaydi.

Ishga tushirish (loyiha ildizidan):  python manage.py runcourierbot
Sozlamalar (.env):  TELEGRAM_COURIER_BOT_TOKEN, TELEGRAM_COURIER_BOT_USERNAME

  • Kuryer /start → Login → Parol (menejer bergan ishchi login-parol; parolli xabar darhol o'chiriladi).
  • Menyu: 🟢 Online (lokatsiya so'raladi) · 🔴 Offline · 📦 Faol buyurtmalarim · 💬 Mijozga yozish · 💰 Bugungi hisobot · 🚪 Chiqish.
  • Buyurtma biriktirilganda (apps/notifications/telegram.py → _send_courier) ma'lumotlar SHU botga keladi,
    📦 Oldim → 🛵 Yo'ldaman → 📍 Keldim → ✅ Yetkazib berildi shu yerdan boshqariladi;
    mijozga xabarlar esa asosiy bot orqali boradi.
"""
import asyncio
import logging
import os
import sys
from typing import Any, Awaitable, Callable

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from aiogram import BaseMiddleware, Bot, Dispatcher  # noqa: E402 — Django sozlangandan keyin
from aiogram.client.default import DefaultBotProperties  # noqa: E402
from aiogram.enums import ParseMode  # noqa: E402
from aiogram.types import BotCommand, MenuButtonCommands, Message, TelegramObject  # noqa: E402
from django.utils import translation  # noqa: E402

from bot import config, courier_i18n, peers  # noqa: E402
from bot.courier_services import get_courier  # noqa: E402
from bot.middlewares.courier_lang import TranslateRequests  # noqa: E402
from bot.handlers import setup_courier_routers  # noqa: E402

log = logging.getLogger("courier_bot")


class CourierMiddleware(BaseMiddleware):
    """
    Har bir hodisaga /login qilgan kuryerni (yoki None) `db_user` sifatida qo'shadi — begonalar hech narsa qila olmaydi.
    Kuryer tili (bot/courier_i18n.py): Django matnlari shu tilda chiqadi, ruscha menyu tugmasi asl matnga qaytariladi.
    """

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        tg_user = data.get("event_from_user")
        courier = await get_courier(tg_user.id) if tg_user else None
        data["db_user"] = courier
        lang = "ru" if courier is not None and courier.language == "ru" else "uz"
        if tg_user:
            courier_i18n.remember(tg_user.id, lang)
        if isinstance(event, Message) and event.text and lang == "ru":
            source = courier_i18n.to_source(event.text)
            if source != event.text:
                event = event.model_copy(update={"text": source})
        token = courier_i18n.CURRENT_LANG.set(lang)
        try:
            with translation.override(lang):
                return await handler(event, data)
        finally:
            courier_i18n.CURRENT_LANG.reset(token)


def build_dispatcher(storage=None) -> Dispatcher:
    from bot.main import fsm_storage

    from bot.middlewares import setup_common

    dp = setup_common(Dispatcher(storage=storage or fsm_storage(prefix="courierbot")))
    dp.message.outer_middleware(CourierMiddleware())
    dp.edited_message.outer_middleware(CourierMiddleware())
    dp.callback_query.outer_middleware(CourierMiddleware())
    dp.include_router(setup_courier_routers())
    return dp


async def on_startup(bot: Bot):
    me = await bot.get_me()
    log.info("Kuryer boti ishga tushdi: @%s (id %s)", me.username, me.id)
    expected = config.courier_username()
    if expected and expected.lower() != (me.username or "").lower():
        log.warning("TELEGRAM_COURIER_BOT_USERNAME (@%s) token egasiga (@%s) mos emas", expected, me.username)
    await bot.set_my_commands([
        BotCommand(command="start", description="Kuryer menyusi / tizimga kirish"),
        BotCommand(command="online", description="🟢 Ishni boshlash (lokatsiya yuborish)"),
        BotCommand(command="offline", description="🔴 Ishni tugatish"),
        BotCommand(command="orders", description="📦 Faol buyurtmalarim"),
        BotCommand(command="report", description="💰 Bugungi hisobot"),
        BotCommand(command="logout", description="🚪 Chiqish"),
    ])
    await bot.set_chat_menu_button(menu_button=MenuButtonCommands())


async def main():
    token = config.courier_token()
    if not token:
        sys.exit("TELEGRAM_COURIER_BOT_TOKEN .env faylida ko'rsatilmagan (kuryer boti tokeni: @BotFather -> /newbot)")
    if token == config.token():
        sys.exit("TELEGRAM_COURIER_BOT_TOKEN asosiy bot tokeni (TELEGRAM_BOT_TOKEN) bilan bir xil bo'lmasligi kerak")
    bot = Bot(token=token, default=DefaultBotProperties(parse_mode=ParseMode.HTML, link_preview_is_disabled=True))
    bot.session.middleware(TranslateRequests())  # kuryerga ketadigan matn — uning tilida
    dp = build_dispatcher()
    dp.startup.register(on_startup)
    await bot.delete_webhook(drop_pending_updates=False)
    from bot.main import heartbeat_loop

    heartbeat = asyncio.create_task(heartbeat_loop("courierbot"))
    try:
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        heartbeat.cancel()
        await peers.close_all()


def run():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit) as e:
        if isinstance(e, SystemExit) and e.code not in (None, 0):
            raise
        log.info("Kuryer boti to'xtatildi")

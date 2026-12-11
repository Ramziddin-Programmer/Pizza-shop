"""
ASOSIY (mijoz) botni ishga tushirish (loyiha ildizidan):  python -m bot
Kuryerlar uchun alohida bot: bot/courier_bot.py → python manage.py runcourierbot

Bot Django ORM bilan bir xil bazada ishlaydi: config/settings.py → .env
(TELEGRAM_BOT_TOKEN, TELEGRAM_ADMIN_CHAT_ID, WEBAPP_URL).
"""
import asyncio
import logging
import os
import sys

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from aiogram import Bot, Dispatcher  # noqa: E402 — Django sozlangandan keyin
from aiogram.client.default import DefaultBotProperties  # noqa: E402
from aiogram.enums import ParseMode  # noqa: E402
from aiogram.types import BotCommand, MenuButtonDefault, MenuButtonWebApp, WebAppInfo  # noqa: E402

from django.conf import settings  # noqa: E402

from bot import config  # noqa: E402
from bot.handlers import setup_routers  # noqa: E402
from bot.middlewares import DbUserMiddleware, setup_common  # noqa: E402

log = logging.getLogger("bot")


async def on_startup(bot: Bot):
    me = await bot.get_me()
    log.info("Bot ishga tushdi: @%s (id %s)", me.username, me.id)
    await bot.set_my_commands([
        BotCommand(command="start", description="Bosh menyu"),
        BotCommand(command="menu", description="🍕 Menyu / Buyurtma berish"),
        BotCommand(command="orders", description="📦 Mening buyurtmalarim"),
        BotCommand(command="bonus", description="🎁 Keshbek ballarim"),
        BotCommand(command="ai", description="✨ Men uchun tavsiya"),
    ])
    url = config.webapp_url()
    # Chat pastidagi "Menyu" tugmasi ham Web App'ni ochadi
    await bot.set_chat_menu_button(
        menu_button=MenuButtonWebApp(text="🍕 Buyurtma", web_app=WebAppInfo(url=url)) if url else MenuButtonDefault()
    )
    if url:
        log.info("Web App: %s", url)
    else:
        log.warning("WEBAPP_URL HTTPS emas yoki namuna (example.com) — Web App tugmasi ko'rsatilmaydi")
    if config.admin_chat_id() is None:
        log.warning("TELEGRAM_ADMIN_CHAT_ID bo'sh: botni guruhga qo'shib /chatid yozing va .env ga yozib qo'ying")


def fsm_storage(prefix: str = "fsm"):
    """
    Chat / "lokatsiya kutilmoqda" holatlari: REDIS_URL bo'lsa Redis'da (bot qayta ishga tushsa ham saqlanadi).
    Asosiy va kuryer botlari bitta Redis'da — kalitlar alohida (prefix + bot ID), holatlar aralashmaydi.
    """
    from aiogram.fsm.storage.memory import MemoryStorage

    url = (os.getenv("REDIS_URL") or "").strip()
    if not url:
        return MemoryStorage()
    from aiogram.fsm.storage.base import DefaultKeyBuilder
    from aiogram.fsm.storage.redis import RedisStorage

    return RedisStorage.from_url(url, key_builder=DefaultKeyBuilder(prefix=prefix, with_bot_id=True),
                                 state_ttl=24 * 3600, data_ttl=24 * 3600)


async def heartbeat_loop(name: str, every: int = 60):
    """Jarayon tirikligini keshga yozib turadi — scheduler watchdog va /healthz/?deep=1 shunga qaraydi."""
    from asgiref.sync import sync_to_async

    from apps.core.monitoring import beat

    while True:
        await sync_to_async(beat, thread_sensitive=False)(name)
        await asyncio.sleep(every)


async def main():
    token = config.token()
    if not token:
        sys.exit("TELEGRAM_BOT_TOKEN .env faylida ko'rsatilmagan")
    bot = Bot(token=token, default=DefaultBotProperties(parse_mode=ParseMode.HTML, link_preview_is_disabled=True))
    dp = setup_common(Dispatcher(storage=fsm_storage()))
    dp.message.outer_middleware(DbUserMiddleware())
    dp.include_router(setup_routers())
    dp.startup.register(on_startup)
    # Webhook qolib ketgan bo'lsa polling ishlamaydi — o'chirib tashlaymiz
    await bot.delete_webhook(drop_pending_updates=False)
    heartbeat = asyncio.create_task(heartbeat_loop("bot"))
    try:
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        heartbeat.cancel()
        from bot import peers

        await peers.close_all()  # chat uchun ochilgan kuryer boti sessiyasi


def run():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit) as e:
        if isinstance(e, SystemExit) and e.code not in (None, 0):
            raise
        log.info("Bot to'xtatildi")

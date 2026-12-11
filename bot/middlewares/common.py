"""
Ikkala bot (asosiy va kuryer) uchun umumiy: bazaga ulanishni yangilash va global xato ushlovchi.

- Bot uzoq yashaydigan jarayon: Django'ning `close_old_connections` (HTTP so'rov boshida/oxirida) bu yerda chaqirilmaydi.
  Postgres qayta ishga tushsa yoki bo'sh ulanishni uzsa, bot qayta ishga tushirilmaguncha har bir so'rov xato berardi.
  Shuning uchun har bir Telegram hodisasidan oldin va keyin eskirgan / buzilgan ulanish yopiladi (keyingi so'rov yangisini ochadi).
- Handler xatosi: logga (Sentry ham oladi) yoziladi, foydalanuvchiga qisqa javob boradi — jim qolmaydi.
"""
import logging
from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware, Dispatcher
from aiogram.types import ErrorEvent, TelegramObject
from asgiref.sync import sync_to_async

log = logging.getLogger("bot.errors")

ERROR_TEXT = "⚠️ Xatolik yuz berdi, birozdan keyin qayta urinib ko'ring."


def _refresh_connections() -> None:
    from django.db import close_old_connections, connection

    # Tranzaksiya ichida (masalan, testlarda) ulanishga tegilmaydi
    if not connection.in_atomic_block:
        close_old_connections()


refresh_connections = sync_to_async(_refresh_connections)


class DbConnectionMiddleware(BaseMiddleware):
    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        await refresh_connections()
        try:
            return await handler(event, data)
        finally:
            await refresh_connections()


async def on_error(event: ErrorEvent) -> bool:
    log.exception("Bot handler xatosi: %s", event.exception, exc_info=event.exception)
    update = event.update
    try:
        if update.callback_query is not None:
            await update.callback_query.answer(ERROR_TEXT, show_alert=True)
        elif update.message is not None and update.message.chat.type == "private":
            await update.message.answer(ERROR_TEXT)
    except Exception:  # noqa: BLE001 — javob yuborib bo'lmasa ham jarayon to'xtamasin
        log.warning("Xato haqida foydalanuvchiga javob yuborib bo'lmadi", exc_info=True)
    return True


def setup_common(dp: Dispatcher) -> Dispatcher:
    dp.update.outer_middleware(DbConnectionMiddleware())
    dp.errors.register(on_error)
    return dp

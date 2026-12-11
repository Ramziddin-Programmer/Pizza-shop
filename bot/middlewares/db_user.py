from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware
from aiogram.types import TelegramObject

from bot.services import get_user


class DbUserMiddleware(BaseMiddleware):
    """Har bir xabarga bazadagi profilni (yoki None) `db_user` sifatida qo'shadi."""

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        tg_user = data.get("event_from_user")
        data["db_user"] = await get_user(tg_user.id) if tg_user else None
        return await handler(event, data)

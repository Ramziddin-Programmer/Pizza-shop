"""Kuryer botiga ketadigan har bir so'rov (matn, tugmalar, alert) — kuryer tilida (bot/courier_i18n.py)."""
from aiogram.client.session.middlewares.base import BaseRequestMiddleware
from asgiref.sync import sync_to_async

from bot import courier_i18n


class TranslateRequests(BaseRequestMiddleware):
    async def __call__(self, make_request, bot, method):
        lang = courier_i18n.CURRENT_LANG.get()
        chat_id = getattr(method, "chat_id", None)
        if chat_id is not None:
            lang = await sync_to_async(courier_i18n.courier_lang)(chat_id)
        if lang == "ru":
            courier_i18n.translate_method(method, lang)
        return await make_request(bot, method)

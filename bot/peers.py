"""
Ikki bot bir-biriga xabar uzatadi (relay chat): mijoz asosiy botda, kuryer — kuryer botida.
Har bir jarayon ikkinchi botni faqat XABAR YUBORISH uchun ochadi (polling qilmaydi).

    bot_for("customer", current) → asosiy (mijoz) bot
    bot_for("courier", current)  → kuryer boti
"""
from aiogram import Bot
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode

from bot import config

_BOTS: dict[str, Bot] = {}


def bot_for(side: str, current: Bot) -> Bot | None:
    token = config.courier_token() if side == "courier" else config.token()
    if not token:
        return None
    if current.token == token:
        return current
    if token not in _BOTS:
        _BOTS[token] = Bot(token=token, default=DefaultBotProperties(parse_mode=ParseMode.HTML, link_preview_is_disabled=True))
        if side == "courier":  # mijozdan kuryerga relay — kuryer tilida
            from bot.middlewares.courier_lang import TranslateRequests

            _BOTS[token].session.middleware(TranslateRequests())
    return _BOTS[token]


async def close_all():
    for b in _BOTS.values():
        await b.session.close()
    _BOTS.clear()

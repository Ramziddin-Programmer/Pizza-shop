from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
    WebAppInfo,
)

from bot import config
from bot.texts import BTN_AI, BTN_BONUS, BTN_MENU, BTN_ORDERS, BTN_PHONE


def main_menu(has_phone: bool) -> ReplyKeyboardMarkup:
    rows = []
    url = config.webapp_url()
    if url:
        rows.append([KeyboardButton(text=BTN_MENU, web_app=WebAppInfo(url=url))])
    rows.append([KeyboardButton(text=BTN_ORDERS), KeyboardButton(text=BTN_BONUS)])
    rows.append([KeyboardButton(text=BTN_AI)])
    if not has_phone:
        rows.append([KeyboardButton(text=BTN_PHONE, request_contact=True)])
    return ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True, input_field_placeholder="Bo'limni tanlang 👇")


def webapp_inline() -> InlineKeyboardMarkup | None:
    url = config.webapp_url()
    if not url:
        return None
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=BTN_MENU, web_app=WebAppInfo(url=url))]])

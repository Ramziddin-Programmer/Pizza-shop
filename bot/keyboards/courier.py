from aiogram.types import InlineKeyboardMarkup, KeyboardButton, ReplyKeyboardMarkup

from bot.texts import (
    BTN_BACK,
    BTN_CHAT_CLOSE,
    BTN_CHAT_CUSTOMER,
    BTN_CHAT_LOCATION,
    BTN_COURIER_ORDERS,
    BTN_LANG,
    BTN_LOGOUT,
    BTN_OFFLINE,
    BTN_ONLINE,
    BTN_REPORT,
    BTN_SEND_LOCATION,
)


def courier_menu() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text=BTN_ONLINE), KeyboardButton(text=BTN_OFFLINE)],
            [KeyboardButton(text=BTN_COURIER_ORDERS), KeyboardButton(text=BTN_CHAT_CUSTOMER)],
            [KeyboardButton(text=BTN_REPORT), KeyboardButton(text=BTN_LANG)],
            [KeyboardButton(text=BTN_LOGOUT)],
        ],
        resize_keyboard=True,
        input_field_placeholder="Kuryer menyusi 👇",
    )


def location_request() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text=BTN_SEND_LOCATION, request_location=True)], [KeyboardButton(text=BTN_BACK)]],
        resize_keyboard=True,
        one_time_keyboard=True,
    )


def chat_keyboard(with_location: bool = True) -> ReplyKeyboardMarkup:
    rows = [[KeyboardButton(text=BTN_CHAT_LOCATION, request_location=True)]] if with_location else []
    rows.append([KeyboardButton(text=BTN_CHAT_CLOSE)])
    return ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True, input_field_placeholder="Xabar yozing…")


def inline(rows: list | None) -> InlineKeyboardMarkup | None:
    """apps.notifications.telegram dagi dict ko'rinishidagi tugmalar → aiogram."""
    return InlineKeyboardMarkup.model_validate({"inline_keyboard": rows}) if rows else None


def phone_request() -> ReplyKeyboardMarkup:
    """Kirishning 2-qadami: Telegram tasdiqlagan o'z raqamini yuborish."""
    from bot.texts import BTN_CONFIRM_PHONE

    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text=BTN_CONFIRM_PHONE, request_contact=True)], [KeyboardButton(text=BTN_BACK)]],
        resize_keyboard=True,
        one_time_keyboard=True,
    )

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup


def cancel_confirm(order_id: int) -> InlineKeyboardMarkup:
    """Tasodifan bekor qilib yubormaslik uchun tasdiq."""
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="❗ Ha, bekor qilinsin", callback_data=f"order:{order_id}:cancelled:yes"),
        InlineKeyboardButton(text="↩️ Orqaga", callback_data=f"order:{order_id}:back"),
    ]])

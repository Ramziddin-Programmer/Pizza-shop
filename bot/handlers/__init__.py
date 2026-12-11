from aiogram import Router

from . import admin, chat, customer


def setup_routers() -> Router:
    """ASOSIY (mijoz) bot: admin guruhi, mijoz ↔ kuryer chat (mijoz tomoni), mijoz menyusi. Kuryer menyusi yo'q."""
    root = Router()
    root.include_router(admin.router)
    root.include_router(chat.make_chat_router("customer"))  # chat rejimidagi xabarlar boshqa handlerlardan oldin
    root.include_router(customer.router)
    return root


def setup_courier_routers() -> Router:
    """KURYER boti (bot/courier_bot.py): chat (kuryer tomoni) va kuryer menyusi."""
    from . import courier

    root = Router()
    root.include_router(chat.make_chat_router("courier"))
    root.include_router(courier.router)
    return root

"""Fon oqimlari baza ulanishini yopadi; botlarning global xato ushlovchisi foydalanuvchiga javob beradi."""
import threading
from types import SimpleNamespace
from unittest import mock

from asgiref.sync import async_to_sync
from django.test import SimpleTestCase

from apps.notifications import telegram


class BackgroundThreadTests(SimpleTestCase):
    def test_connections_closed_even_if_task_fails(self):
        done = threading.Event()

        def boom():
            raise RuntimeError("x")

        with (
            self.assertLogs("apps.notifications.telegram", "ERROR"),
            mock.patch("django.db.connections.close_all", side_effect=lambda: done.set()) as close_all,
        ):
            telegram.run_in_background(boom)
            self.assertTrue(done.wait(5))
        close_all.assert_called_once()


class BotErrorHandlerTests(SimpleTestCase):
    def test_private_message_gets_generic_reply(self):
        from bot.middlewares.common import ERROR_TEXT, on_error

        answer = mock.AsyncMock()
        message = SimpleNamespace(chat=SimpleNamespace(type="private"), answer=answer)
        event = SimpleNamespace(exception=RuntimeError("x"), update=SimpleNamespace(callback_query=None, message=message))
        with self.assertLogs("bot.errors", "ERROR"):
            self.assertTrue(async_to_sync(on_error)(event))
        answer.assert_awaited_once_with(ERROR_TEXT)

    def test_callback_gets_alert(self):
        from bot.middlewares.common import ERROR_TEXT, on_error

        cq = SimpleNamespace(answer=mock.AsyncMock())
        event = SimpleNamespace(exception=RuntimeError("x"), update=SimpleNamespace(callback_query=cq, message=None))
        with self.assertLogs("bot.errors", "ERROR"):
            async_to_sync(on_error)(event)
        cq.answer.assert_awaited_once_with(ERROR_TEXT, show_alert=True)

    def test_setup_common_registers_middleware_and_error_handler(self):
        import inspect

        from aiogram import Dispatcher

        from bot import courier_bot, main
        from bot.middlewares.common import DbConnectionMiddleware, setup_common

        dp = setup_common(Dispatcher())
        self.assertTrue(any(isinstance(m, DbConnectionMiddleware) for m in dp.update.outer_middleware))
        self.assertTrue(dp.errors.handlers)
        # Ikkala bot ham shu sozlamadan o'tadi (routerlar yagona — dispatcherni testda qayta qurib bo'lmaydi)
        self.assertIn("setup_common(", inspect.getsource(main.main))
        self.assertIn("setup_common(", inspect.getsource(courier_bot.build_dispatcher))

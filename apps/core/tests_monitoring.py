"""Monitoring (Telegram ogohlantirishlari, heartbeat, /healthz/?deep=1), email sozlanmaganda parol tiklash, deploy tekshiruvlari."""
import json
import logging
import smtplib
import time
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.core import monitoring
from apps.core.checks import pizzashop_deploy_checks

ALERTS_ON = {"TELEGRAM_ALERT_CHAT_ID": "-100500", "TELEGRAM_BOT_TOKEN": "123:test"}


class SyncThread:
    """threading.Thread o'rniga: target darhol (shu oqimda) bajariladi."""

    def __init__(self, target, args=(), daemon=None):
        self.target, self.args = target, args

    def start(self):
        self.target(*self.args)


class MonitoringTestCase(TestCase):
    def setUp(self):
        cache.clear()
        patcher = mock.patch("apps.core.monitoring.threading.Thread", SyncThread)
        patcher.start()
        self.addCleanup(patcher.stop)
        sender = mock.patch("apps.notifications.telegram.send_message")
        self.send = sender.start()
        self.addCleanup(sender.stop)


class AlertHandlerTests(MonitoringTestCase):
    def make_record(self, name="apps.orders", msg="Buyurtma xatosi", level=logging.ERROR, exc=None):
        exc_info = (type(exc), exc, None) if exc else None
        return logging.LogRecord(name, level, "/app/apps/orders/services.py", 42, msg, (), exc_info)

    @override_settings(**ALERTS_ON)
    def test_error_is_sent_once_per_throttle_window(self):
        handler = monitoring.TelegramAlertHandler()
        record = self.make_record(exc=ValueError("narx manfiy"))
        handler.emit(record)
        handler.emit(record)  # xuddi shu joydagi xato — 10 daqiqa ichida takrorlanmaydi
        self.assertEqual(self.send.call_count, 1)
        chat_id, text = self.send.call_args.args
        self.assertEqual(chat_id, "-100500")
        self.assertIn("ValueError: narx manfiy", text)
        self.assertIn("services.py:42", text)

    @override_settings(**ALERTS_ON)
    def test_html_is_escaped(self):
        monitoring.TelegramAlertHandler().emit(self.make_record(msg="<script>x</script>"))
        self.assertIn("&lt;script&gt;", self.send.call_args.args[1])

    @override_settings(**ALERTS_ON)
    def test_disallowed_host_noise_ignored(self):
        monitoring.TelegramAlertHandler().emit(self.make_record(name="django.security.DisallowedHost"))
        self.send.assert_not_called()

    @override_settings(TELEGRAM_ALERT_CHAT_ID="", TELEGRAM_BOT_TOKEN="123:test")
    def test_disabled_without_alert_chat(self):
        monitoring.TelegramAlertHandler().emit(self.make_record())
        self.send.assert_not_called()

    @override_settings(**ALERTS_ON)
    def test_telegram_failure_does_not_raise(self):
        self.send.side_effect = OSError("tarmoq yo'q")
        monitoring.TelegramAlertHandler().emit(self.make_record())  # xato tashqariga chiqmasligi kerak


@override_settings(TELEGRAM_COURIER_BOT_TOKEN="", **ALERTS_ON)
class WatchdogTests(MonitoringTestCase):
    def setUp(self):
        super().setUp()
        patcher = mock.patch("apps.core.monitoring.shared_cache", return_value=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_alive_bot_no_alert(self):
        monitoring.beat("bot")
        self.assertEqual(monitoring.watchdog()["bot"], "ok")
        self.send.assert_not_called()

    def test_silent_bot_alert_then_recovery(self):
        now = time.time()
        cache.set("hb:bot", int(now - 600), 3600)
        self.assertEqual(monitoring.watchdog(now)["bot"], "stale")
        self.assertIn("ishlamayapti", self.send.call_args.args[1])
        monitoring.watchdog(now + 60)  # hali ham jim — takroriy xabar yo'q
        self.assertEqual(self.send.call_count, 1)
        monitoring.beat("bot")
        monitoring.watchdog()
        self.assertEqual(self.send.call_count, 2)
        self.assertIn("qayta ishlayapti", self.send.call_args.args[1])

    def test_courier_bot_not_monitored_without_token(self):
        self.assertNotIn("courierbot", monitoring.watchdog())

    def test_local_memory_cache_skips_checks(self):
        with mock.patch("apps.core.monitoring.shared_cache", return_value=False):
            self.assertEqual(monitoring.watchdog(), {})
        self.send.assert_not_called()


@override_settings(TELEGRAM_BOT_TOKEN="", TELEGRAM_COURIER_BOT_TOKEN="")
class DeepHealthzTests(TestCase):
    def setUp(self):
        cache.clear()

    def test_plain_healthz_ignores_processes(self):
        self.assertEqual(self.client.get(reverse("healthz")).status_code, 200)

    def test_deep_healthz_reports_stale_scheduler(self):
        with mock.patch("apps.core.monitoring.shared_cache", return_value=True):
            res = self.client.get(reverse("healthz"), {"deep": "1"})
            self.assertEqual(res.status_code, 503)
            self.assertEqual(res.json()["scheduler"], "stale")
            monitoring.beat("scheduler")
            res = self.client.get(reverse("healthz"), {"deep": "1"})
            self.assertEqual(res.status_code, 200)
            self.assertEqual(res.json()["scheduler"], "ok")


class PasswordResetEmailTests(TestCase):
    def post(self, email="boss@mail.uz"):
        return self.client.post(reverse("accounts:password_reset"), json.dumps({"email": email}), content_type="application/json")

    @override_settings(EMAIL_ENABLED=False)
    def test_unconfigured_email_gives_clear_error_not_500(self):
        res = self.post()
        self.assertEqual(res.status_code, 503)
        self.assertIn("form", res.json()["errors"])

    def test_smtp_failure_still_same_answer(self):
        get_user_model().objects.create_user(username="boss", email="boss@mail.uz", password="Very-Strong-Pass-1")
        with mock.patch("django.contrib.auth.forms.PasswordResetForm.send_mail", side_effect=smtplib.SMTPException("down")), \
                self.assertLogs("apps.accounts.views", level="ERROR"):
            res = self.post()
        self.assertEqual((res.status_code, res.json()), (200, {"ok": True}))

    def test_staff_login_shows_reset_form_only_when_email_works(self):
        url = reverse("accounts:staff_login")
        with override_settings(EMAIL_ENABLED=True):
            self.assertContains(self.client.get(url), 'id="reset-email"')
        with override_settings(EMAIL_ENABLED=False):
            self.assertNotContains(self.client.get(url), 'id="reset-email"')


class DeployChecksTests(TestCase):
    def ids(self):
        return {w.id for w in pizzashop_deploy_checks(None)}

    @override_settings(DEBUG=False, EMAIL_ENABLED=False, SENTRY_DSN="", TELEGRAM_ALERT_CHAT_ID="")
    def test_warns_about_email_and_monitoring(self):
        self.assertTrue({"pizzashop.W006", "pizzashop.W007"} <= self.ids())

    @override_settings(DEBUG=False, EMAIL_ENABLED=True, SENTRY_DSN="", TELEGRAM_ALERT_CHAT_ID="-1")
    def test_quiet_when_configured(self):
        self.assertFalse({"pizzashop.W006", "pizzashop.W007"} & self.ids())

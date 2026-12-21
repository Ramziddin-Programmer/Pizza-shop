"""Telegram orqali kirish (Web App initData, Login Widget) va profilni bog'lash."""
import hashlib
import hmac
import json
import time
from decimal import Decimal
from unittest import mock
from urllib.parse import urlencode

from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.accounts.telegram_auth import (
    TelegramAuthError,
    link_telegram_user,
    verify_login_widget,
    verify_webapp_init_data,
)

TOKEN = "123456:TEST-token"


def make_init_data(user: dict, *, token=TOKEN, auth_date=None) -> str:
    fields = {"auth_date": str(auth_date or int(time.time())), "query_id": "AAH", "user": json.dumps(user)}
    check = "\n".join(f"{k}={v}" for k, v in sorted(fields.items()))
    secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    fields["hash"] = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    return urlencode(fields)


def make_widget(data: dict, *, token=TOKEN) -> dict:
    data = {"auth_date": str(int(time.time())), **data}
    check = "\n".join(f"{k}={v}" for k, v in sorted(data.items()))
    data["hash"] = hmac.new(hashlib.sha256(token.encode()).digest(), check.encode(), hashlib.sha256).hexdigest()
    return data


@override_settings(TELEGRAM_BOT_TOKEN=TOKEN, TELEGRAM_ADMIN_CHAT_ID="")
class SignatureTests(TestCase):
    def test_webapp_valid(self):
        tg = verify_webapp_init_data(make_init_data({"id": 42, "first_name": "Aziz"}))
        self.assertEqual(tg["id"], 42)

    def test_webapp_wrong_token(self):
        with self.assertRaises(TelegramAuthError):
            verify_webapp_init_data(make_init_data({"id": 42}, token="999:other"))

    def test_webapp_expired(self):
        with self.assertRaises(TelegramAuthError):
            verify_webapp_init_data(make_init_data({"id": 42}, auth_date=int(time.time()) - 3 * 86400))

    def test_widget_valid_and_tampered(self):
        data = make_widget({"id": "42", "first_name": "Aziz", "username": "aziz"})
        self.assertEqual(verify_login_widget(data)["id"], 42)
        with self.assertRaises(TelegramAuthError):
            verify_login_widget({**data, "id": "43"})


@override_settings(TELEGRAM_BOT_TOKEN=TOKEN, TELEGRAM_ADMIN_CHAT_ID="")
class LinkingTests(TestCase):
    def test_creates_customer_without_password(self):
        user = link_telegram_user({"id": 7, "first_name": "Ali", "username": "ali_tg"})
        self.assertEqual(user.telegram_id, 7)
        self.assertTrue(user.is_customer)
        self.assertFalse(user.has_usable_password())
        self.assertEqual(link_telegram_user({"id": 7}).pk, user.pk)

    def test_contact_does_not_merge_into_unverified_password_account(self):
        # Raqami tasdiqlanmagan sayt profili: begona odam shu raqam bilan ro'yxatdan o'tgan bo'lishi mumkin
        site_user = User.objects.create_user(email="a@mail.uz", phone="+998901234567", password="Xx-12345678")
        stub = link_telegram_user({"id": 7, "first_name": "Ali"})
        with self.assertRaises(TelegramAuthError):
            link_telegram_user({"id": 7}, phone="998901234567")
        site_user.refresh_from_db()
        self.assertIsNone(site_user.telegram_id)
        self.assertTrue(User.objects.filter(pk=stub.pk).exists())

    def test_contact_links_verified_password_account_by_phone(self):
        site_user = User.objects.create_user(email="a@mail.uz", phone="+998901234567", password="Xx-12345678",
                                             phone_verified_at=timezone.now())
        stub = link_telegram_user({"id": 7, "first_name": "Ali"})
        user = link_telegram_user({"id": 7}, phone="998901234567")
        self.assertEqual(user.pk, site_user.pk)
        self.assertEqual(user.telegram_id, 7)
        self.assertFalse(User.objects.filter(pk=stub.pk).exists())

    def test_contact_moves_telegram_orders_and_cart_to_site_account(self):
        from apps.orders.models import AbandonedCart, Order

        site_user = User.objects.create_user(email="a@mail.uz", phone="+998901234567", password="Xx-12345678",
                                             phone_verified_at=timezone.now())
        tg_user = link_telegram_user({"id": 7, "first_name": "Ali"})
        order = Order.objects.create(user=tg_user, customer_name="Ali", phone="+998901234567")
        AbandonedCart.objects.create(user=tg_user, items=[])
        user = link_telegram_user({"id": 7}, phone="998901234567")
        self.assertEqual(user.pk, site_user.pk)
        order.refresh_from_db()
        self.assertEqual(order.user_id, site_user.pk)
        self.assertTrue(AbandonedCart.objects.filter(user=site_user).exists())
        self.assertFalse(User.objects.filter(pk=tg_user.pk).exists())

    def test_contact_merges_into_passwordless_account(self):
        # Parolsiz profil (masalan, operator yaratgan) — unga hech kim parol bilan kira olmaydi, birlashtirish xavfsiz
        owner = User.objects.create_user(phone="+998901234567")
        stub = link_telegram_user({"id": 7, "first_name": "Ali"})
        user = link_telegram_user({"id": 7}, phone="998901234567")
        self.assertEqual(user.pk, owner.pk)
        self.assertEqual(user.telegram_id, 7)
        self.assertFalse(User.objects.filter(pk=stub.pk).exists())

    def test_logged_in_site_user_links_telegram(self):
        site_user = User.objects.create_user(email="a@mail.uz", phone="+998901234567", password="Xx-12345678")
        stub = link_telegram_user({"id": 7, "first_name": "Ali"})
        user = link_telegram_user({"id": 7}, current=site_user)
        self.assertEqual(user.pk, site_user.pk)
        self.assertEqual(user.telegram_id, 7)
        self.assertFalse(User.objects.filter(pk=stub.pk).exists())

    def test_phone_of_other_telegram_account_refused(self):
        User.objects.create_user(phone="+998901234567", telegram_id=1)
        with self.assertRaises(TelegramAuthError):
            link_telegram_user({"id": 2}, phone="+998901234567")


@override_settings(TELEGRAM_BOT_TOKEN=TOKEN, TELEGRAM_ADMIN_CHAT_ID="")
class LoginViewTests(TestCase):
    def post(self, name, body):
        return self.client.post(reverse(name), data=json.dumps(body), content_type="application/json")

    def test_webapp_login(self):
        res = self.post("accounts:telegram_webapp", {"initData": make_init_data({"id": 42, "first_name": "Aziz"})})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["user"]["name"], "Aziz")
        self.assertTrue(self.client.session["tg_webapp"])
        self.assertEqual(int(self.client.session["_auth_user_id"]), User.objects.get(telegram_id=42).pk)

    def test_webapp_login_bad_signature(self):
        res = self.post("accounts:telegram_webapp", {"initData": make_init_data({"id": 42}, token="1:x")})
        self.assertEqual(res.status_code, 403)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_widget_login(self):
        res = self.post("accounts:telegram_widget", {"auth": make_widget({"id": "5", "first_name": "Vali"})})
        self.assertEqual(res.status_code, 200)
        self.assertFalse(self.client.session["tg_webapp"])

    def test_webapp_page_can_be_framed(self):
        res = self.client.get("/webapp/")
        self.assertEqual(res.status_code, 200)
        self.assertNotIn("X-Frame-Options", res.headers)
        self.assertContains(res, "telegram-web-app.js")


@override_settings(TELEGRAM_BOT_TOKEN=TOKEN, TELEGRAM_ADMIN_CHAT_ID="-100500")
class StatusNotificationTests(TestCase):
    def setUp(self):
        from apps.orders.models import Order

        self.customer = User.objects.create_user(phone="+998901112233", telegram_id=777)
        self.order = Order.objects.create(
            user=self.customer, customer_name="Ali", phone="+998901112233", telegram_chat_id=777,
            total=Decimal("50000"), admin_message_id=10,
        )

    def test_set_status_notifies_customer_and_edits_group_message(self):
        from apps.notifications import telegram

        calls = []
        with mock.patch.object(telegram, "call", side_effect=lambda m, p, **kw: calls.append((m, p)) or {"result": {}}), \
                mock.patch.object(telegram, "run_in_background", side_effect=lambda fn, *a: fn(*a)), \
                self.captureOnCommitCallbacks(execute=True):
            self.order.set_status(self.order.Status.COOKING)
        methods = {m: p for m, p in calls}
        self.assertEqual(methods["sendMessage"]["chat_id"], 777)
        self.assertIn("tayyorlanmoqda", methods["sendMessage"]["text"])
        edit = methods["editMessageText"]
        self.assertEqual(edit["message_id"], 10)
        callbacks = [b["callback_data"] for row in edit["reply_markup"]["inline_keyboard"] for b in row]
        self.assertNotIn(f"order:{self.order.pk}:cooking", callbacks)
        # State machine: faqat keyingi qadam (Tayyor) va Bekor qilish
        self.assertIn(f"order:{self.order.pk}:ready", callbacks)
        self.assertIn(f"order:{self.order.pk}:cancelled", callbacks)
        self.assertNotIn(f"order:{self.order.pk}:accepted", callbacks)
        self.assertNotIn(f"order:{self.order.pk}:on_the_way", callbacks)

    def test_bot_service_changes_status(self):
        from types import SimpleNamespace

        from asgiref.sync import async_to_sync

        from bot.services import change_order_status

        manager = User.objects.create_user(username="m", telegram_id=555, role=User.Role.MANAGER)
        tg = SimpleNamespace(id=555, username="boss", full_name="Boss")
        with mock.patch("apps.notifications.telegram.notify_status_change") as notify, \
                self.captureOnCommitCallbacks(execute=True):
            ok, _ = async_to_sync(change_order_status)(self.order.pk, "accepted", tg)
        # holat allaqachon "accepted" (default) — o'zgarmaydi
        self.assertFalse(ok)
        with mock.patch("apps.notifications.telegram.notify_status_change") as notify, \
                self.captureOnCommitCallbacks(execute=True):
            ok, _ = async_to_sync(change_order_status)(self.order.pk, "on_the_way", tg)
        self.assertTrue(ok)
        notify.assert_called_once_with(self.order.pk)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, "on_the_way")
        self.assertEqual(self.order.status_history.last().changed_by, manager)


def make_contact_response(contact: dict, *, token=TOKEN) -> str:
    fields = {"auth_date": str(int(time.time())), "contact": json.dumps(contact)}
    check = "\n".join(f"{k}={v}" for k, v in sorted(fields.items()))
    secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    fields["hash"] = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    return urlencode(fields)


@override_settings(TELEGRAM_BOT_TOKEN=TOKEN, TELEGRAM_ADMIN_CHAT_ID="")
class WebAppPhoneTests(TestCase):
    def post(self, name, body):
        return self.client.post(reverse(name), data=json.dumps(body), content_type="application/json")

    def login_webapp(self, tg_id=42):
        self.post("accounts:telegram_webapp", {"initData": make_init_data({"id": tg_id, "first_name": "Aziz"})})

    def test_contact_saves_phone(self):
        self.login_webapp()
        res = self.post("accounts:telegram_contact", {"response": make_contact_response({"user_id": 42, "phone_number": "998901234567"})})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["user"]["phone"], "+998901234567")
        self.assertEqual(User.objects.get(telegram_id=42).phone, "+998901234567")

    def test_contact_of_someone_else_refused(self):
        self.login_webapp()
        res = self.post("accounts:telegram_contact", {"response": make_contact_response({"user_id": 99, "phone_number": "998901234567"})})
        self.assertEqual(res.status_code, 403)

    def test_contact_of_unverified_site_account_phone_refused(self):
        site_user = User.objects.create_user(email="a@mail.uz", phone="+998901234567", password="Xx-12345678")
        self.login_webapp()
        res = self.post("accounts:telegram_contact", {"response": make_contact_response({"user_id": 42, "phone_number": "+998901234567"})})
        self.assertEqual(res.status_code, 400)
        self.assertIn("phone", res.json()["errors"])
        self.assertNotEqual(int(self.client.session["_auth_user_id"]), site_user.pk)

    def test_password_login_then_webapp_links_telegram(self):
        site_user = User.objects.create_user(email="a@mail.uz", phone="+998901234567", password="Xx-12345678")
        self.client.force_login(site_user, backend="apps.accounts.backends.IdentifierBackend")
        self.login_webapp()
        site_user.refresh_from_db()
        self.assertEqual(site_user.telegram_id, 42)
        self.assertEqual(int(self.client.session["_auth_user_id"]), site_user.pk)

    def test_pages_frameable_only_by_telegram(self):
        res = self.client.get("/")
        self.assertNotIn("X-Frame-Options", res.headers)
        self.assertIn("https://web.telegram.org", res.headers["Content-Security-Policy"])

    @override_settings(WEBAPP_URL="https://abc.trycloudflare.com")
    def test_webapp_url_gets_entry_path(self):
        from bot import config

        self.assertEqual(config.webapp_url(), "https://abc.trycloudflare.com/webapp/")
        with self.settings(WEBAPP_URL="https://example.com/webapp/"):
            self.assertIsNone(config.webapp_url())


@override_settings(TELEGRAM_BOT_TOKEN=TOKEN, TELEGRAM_ADMIN_CHAT_ID="-100500")
class WebAppOrderToGroupTests(TestCase):
    def test_new_order_message_has_status_buttons(self):
        from apps.notifications import telegram
        from apps.orders.models import Order

        user = User.objects.create_user(phone="+998901112233", telegram_id=777)
        order = Order.objects.create(user=user, customer_name="Ali", phone="+998901112233", telegram_chat_id=777,
                                     source=Order.Source.TELEGRAM_WEBAPP, total=Decimal("50000"))
        calls = []
        with mock.patch.object(telegram, "call", side_effect=lambda m, p, **kw: calls.append(p) or {"result": {"message_id": 5}}):
            telegram._send_new_order(order.pk)
        group, customer = calls
        self.assertEqual(group["chat_id"], "-100500")
        self.assertIn("Telegram Web App", group["text"])
        self.assertIn(f"order:{order.pk}:cooking", json.dumps(group["reply_markup"]))
        self.assertEqual(customer["chat_id"], 777)
        order.refresh_from_db()
        self.assertEqual(order.admin_message_id, 5)



class TelegramLinkLoginTests(TestCase):
    """Saytdagi "Telegram orqali kirish": bot havolasi → botda raqam ulashiladi → sayt o'zi kiradi."""

    def setUp(self):
        from django.core.cache import cache

        cache.clear()
        patcher = mock.patch("apps.accounts.views._bot_username", return_value="pizza_test_bot")
        patcher.start()
        self.addCleanup(patcher.stop)

    def start(self):
        from apps.accounts import telegram_link

        res = self.client.post(reverse("accounts:telegram_link_start"), content_type="application/json")
        self.assertEqual(res.status_code, 200)
        url = res.json()["url"]
        self.assertTrue(url.startswith("https://t.me/pizza_test_bot?start=" + telegram_link.PREFIX))
        return url.split("start=" + telegram_link.PREFIX)[1]

    def poll(self):
        return self.client.get(reverse("accounts:telegram_link_poll")).json()

    def test_bot_contact_logs_the_site_in(self):
        from apps.accounts import telegram_link

        token = self.start()
        self.assertEqual(self.poll(), {"ok": True, "done": False, "expired": False})
        tg_user = link_telegram_user({"id": 77, "first_name": "Vali"}, phone="998901112233")  # bot: kontakt ulashildi
        self.assertTrue(telegram_link.complete(token, tg_user))
        data = self.poll()
        self.assertTrue(data["done"])
        self.assertEqual(int(self.client.session["_auth_user_id"]), tg_user.pk)
        self.assertFalse(telegram_link.complete(token, tg_user))  # bir martalik

    def test_unverified_phone_cannot_complete(self):
        from apps.accounts import telegram_link

        token = self.start()
        tg_user = link_telegram_user({"id": 77, "first_name": "Vali"})  # raqam ulashilmagan
        self.assertFalse(telegram_link.complete(token, tg_user))
        self.assertFalse(self.poll()["done"])

    def test_other_browser_cannot_use_the_token(self):
        from apps.accounts import telegram_link

        token = self.start()
        tg_user = link_telegram_user({"id": 77, "first_name": "Vali"}, phone="998901112233")
        telegram_link.complete(token, tg_user)
        other = self.client_class()
        self.assertFalse(other.get(reverse("accounts:telegram_link_poll")).json()["done"])

    def test_logged_in_password_user_gets_telegram_merged(self):
        from apps.accounts import telegram_link
        from apps.orders.models import Order

        site_user = User.objects.create_user(email="a@mail.uz", phone="+998901112233", password="Xx-12345678")
        self.client.force_login(site_user, backend="apps.accounts.backends.IdentifierBackend")
        token = self.start()
        tg_user = link_telegram_user({"id": 77, "first_name": "Vali"})
        tg_user.phone, tg_user.phone_verified_at = "+998901112244", timezone.now()
        tg_user.save()
        order = Order.objects.create(user=tg_user, customer_name="V", phone="+998901112244")
        telegram_link.complete(token, tg_user)
        self.assertTrue(self.poll()["done"])
        site_user.refresh_from_db()
        order.refresh_from_db()
        self.assertEqual((site_user.telegram_id, order.user_id), (77, site_user.pk))
        self.assertEqual(int(self.client.session["_auth_user_id"]), site_user.pk)
        self.assertIsNone(site_user.phone_verified_at)  # boshqa raqam — sayt raqami tasdiqlanmaydi


@override_settings(TELEGRAM_BOT_TOKEN=TOKEN, TELEGRAM_ADMIN_CHAT_ID="", CUSTOMER_TELEGRAM_ONLY=True, RATELIMIT_ENABLED=False)
class TelegramOnlyModeTests(TestCase):
    """SMS ulanmaguncha: mijoz faqat Telegram orqali kiradi; akkauntlar aralashmaydi; buyurtma — tasdiqlangan raqam bilan."""

    def post(self, name, body):
        return self.client.post(reverse(name), data=json.dumps(body), content_type="application/json")

    def test_sms_password_google_endpoints_closed(self):
        for name, body in [
            ("accounts:phone_start", {"phone": "+998901234567"}),
            ("accounts:phone_verify", {"phone": "+998901234567", "code": "1234"}),
            ("accounts:otp_send", {"phone": "+998901234567"}),
            ("accounts:otp_verify", {"phone": "+998901234567", "code": "1234"}),
            ("accounts:phone_change_send", {"phone": "+998901234567"}),
            ("accounts:phone_change_verify", {"phone": "+998901234567", "code": "1234"}),
            ("accounts:signup", {"name": "Ali", "email": "a@mail.uz", "phone": "+998901234567", "password": "Xx-12345678"}),
            ("accounts:google_login", {"credential": "x"}),
        ]:
            res = self.post(name, body)
            self.assertEqual(res.status_code, 404, name)
            self.assertNotIn("debugCode", res.json(), name)
        self.assertFalse(User.objects.exists())

    def test_customer_password_login_refused_staff_allowed(self):
        User.objects.create_user("mijoz", email="m@mail.uz", password="Xx-12345678")
        User.objects.create_user("menejer", password="Xx-12345678", role=User.Role.MANAGER)
        res = self.post("accounts:login", {"identifier": "mijoz", "password": "Xx-12345678"})
        self.assertEqual(res.status_code, 400)
        self.assertNotIn("_auth_user_id", self.client.session)
        res = self.post("accounts:login", {"identifier": "menejer", "password": "Xx-12345678", "staff": True})
        self.assertEqual(res.status_code, 200)

    def test_login_modal_has_no_sms_form(self):
        res = self.client.get(reverse("core:home"))
        self.assertNotContains(res, 'id="cust-phone"')
        self.assertContains(res, "telegramLogin()")

    def test_other_telegram_account_is_separate_profile(self):
        # A akkaunti bilan kirgan brauzerda B akkaunti bilan kirilsa — B ning o'z profili, A ga tegmaydi
        self.post("accounts:telegram_webapp", {"initData": make_init_data({"id": 1, "first_name": "A"})})
        a = User.objects.get(telegram_id=1)
        self.post("accounts:telegram_webapp", {"initData": make_init_data({"id": 2, "first_name": "B"})})
        b = User.objects.get(telegram_id=2)
        self.assertNotEqual(a.pk, b.pk)
        self.assertEqual(int(self.client.session["_auth_user_id"]), b.pk)
        a.refresh_from_db()
        self.assertEqual(a.telegram_id, 1)

    def test_site_session_is_not_merged_into_telegram(self):
        # Eski (parolli) sessiyadagi mijoz Telegram bilan kirsa — Telegram unga ulanmaydi (aralashmaydi)
        old = User.objects.create_user(email="o@mail.uz", phone="+998901111111", password="Xx-12345678")
        self.client.force_login(old)
        self.post("accounts:telegram_webapp", {"initData": make_init_data({"id": 9, "first_name": "T"})})
        old.refresh_from_db()
        self.assertIsNone(old.telegram_id)
        self.assertNotEqual(User.objects.get(telegram_id=9).pk, old.pk)

    def test_order_needs_telegram_verified_phone(self):
        user = User.objects.create_user("t1", telegram_id=5)  # Telegram bilan kirgan, raqam ulashilmagan
        self.client.force_login(user)
        res = self.post("orders:place", {"items": [], "phone": "+998901234567"})
        self.assertEqual(res.status_code, 401)
        self.assertTrue(res.json()["needLogin"])
        self.client.logout()
        res = self.post("orders:place", {"items": []})  # mehmon — buyurtma yo'q
        self.assertEqual(res.status_code, 401)

    def test_order_phone_forced_to_own_verified_phone(self):
        from unittest import mock as _m
        user = User.objects.create_user("t2", telegram_id=6, phone="+998901112233", phone_verified_at=timezone.now())
        self.client.force_login(user)
        with _m.patch("apps.orders.views.place_order", side_effect=lambda data, *a, **k: self.fail(data["phone"])
                      if data["phone"] != "+998901112233" else (_ for _ in ()).throw(RuntimeError("ok"))):
            with self.assertRaisesMessage(RuntimeError, "ok"):
                self.post("orders:place", {"items": [], "phone": "+998907777777"})

    def test_legacy_unverified_password_profile_claimed_via_telegram(self):
        old = User.objects.create_user(email="l@mail.uz", phone="+998903334455", password="Xx-12345678")
        user = link_telegram_user({"id": 77}, phone="+998903334455")
        self.assertEqual(user.pk, old.pk)
        self.assertEqual(user.telegram_id, 77)
        self.assertIsNotNone(user.phone_verified_at)

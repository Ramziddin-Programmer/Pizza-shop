"""
Jonli zanjir: Mijoz → Menejer → Kuryer.
  - kuryer login qilganda / bosh sahifani ochganda — o'z paneli (Smart Redirect);
  - menejer Online kuryerga biriktiradi → kuryerning Telegramiga tafsilotlar, mijoz telefoni, lokatsiya;
  - kuryer "📦 Oldim" / "🛵 Yo'ldaman" / "📍 Keldim" → mijozga xabar (kuryer telefoni bilan);
  - "✅ Yetkazib berildi" faqat kuryerda: buyurtma yopiladi, mijozga xabar, yakunlangan buyurtmalar +1;
  - botdagi /courier — Telegramni test kuryer hisobiga ulash.
"""
import json
from types import SimpleNamespace
from unittest import mock

from asgiref.sync import async_to_sync
from django.test import override_settings
from django.urls import reverse

from apps.notifications import telegram

from .models import Order
from .services import place_order
from .tests import WED_13, CheckoutBase, User


def post(client, url, body):
    return client.post(url, json.dumps(body), content_type="application/json")


class SmartRedirectTests(CheckoutBase):
    def setUp(self):
        super().setUp()
        self.courier = User.objects.create_user("courier", password="demo-Pass-1", role=User.Role.COURIER, branch=self.branch)

    def test_courier_login_redirects_to_courier_panel(self):
        res = post(self.client, reverse("accounts:login"), {"identifier": "courier", "password": "demo-Pass-1"})
        self.assertEqual(res.json()["redirect"], reverse("dashboard:courier_home"))
        # Bosh sahifa (mijoz sahifasi) kuryerni o'z paneliga yo'naltiradi — Mini App va eski havolalar ham
        home = self.client.get(reverse("core:home"))
        self.assertRedirects(home, reverse("dashboard:courier_home"), fetch_redirect_response=False)
        panel = self.client.get(reverse("dashboard:courier_home"))
        self.assertContains(panel, "courierPanel")
        self.assertNotContains(panel, "Back to the site")

    def test_customer_stays_on_home(self):
        self.client.force_login(self.customer)
        self.assertEqual(self.client.get(reverse("core:home")).status_code, 200)


@override_settings(TELEGRAM_BOT_TOKEN="test-token", TELEGRAM_COURIER_BOT_TOKEN="courier-token",
                   TELEGRAM_ADMIN_CHAT_ID="-100", SITE_URL="https://pizza.test")
class CourierChainTests(CheckoutBase):
    def setUp(self):
        super().setUp()
        self.manager = User.objects.create_user("mgr", password="x", role=User.Role.MANAGER, branch=self.branch)
        self.courier = User.objects.create_user(
            "courier", password="x", role=User.Role.COURIER, courier_tg_id=555, is_online=True, branch=self.branch,
            phone="+998901112299", first_name="Sardor",
        )
        # Fon oqimi o'rniga darhol (test uchun)
        patcher = mock.patch.object(telegram, "run_in_background", side_effect=lambda fn, *a: fn(*a))
        patcher.start()
        self.addCleanup(patcher.stop)

    def messages_to(self, send, chat_id):
        return [c.args[1] for c in send.call_args_list if c.args[0] == chat_id]

    def act(self, send, action, order):
        with self.captureOnCommitCallbacks(execute=True):
            order.refresh_from_db()
            res = post(self.client, reverse("dashboard:courier_action"), {"action": action, "order": order.pk, "code": order.delivery_code})
        self.assertEqual(res.status_code, 200, res.content)
        return self.messages_to(send, 111)

    def test_full_chain(self):
        order = place_order(self.data(), self.customer, now=WED_13)
        self.assertEqual(order.telegram_chat_id, 111)  # mijozning telegram_id si buyurtmaga saqlandi
        delivered_before = Order.objects.filter(user=self.customer, status=Order.Status.DELIVERED).count()

        with mock.patch.object(telegram, "send_message") as send, mock.patch.object(telegram, "call"):
            # 1) Menejer: Online kuryerga biriktiradi → kuryer Telegramiga tafsilotlar
            self.client.force_login(self.manager)
            with self.captureOnCommitCallbacks(execute=True):
                res = post(self.client, reverse("dashboard:manager_action"), {"action": "assign", "order": order.pk, "courier": self.courier.pk})
            self.assertEqual(res.status_code, 200)
            to_courier = self.messages_to(send, 555)
            self.assertEqual(len(to_courier), 1)
            # Kuryerga — faqat kuryer boti orqali; to'lov turi ham ko'rsatiladi
            self.assertEqual([c.kwargs.get("bot") for c in send.call_args_list if c.args[0] == 555], ["courier"])
            self.assertIn("To'lov turi", to_courier[0])
            self.assertIn("+998901112233", to_courier[0])  # mijoz buyurtmada kiritgan telefon
            self.assertIn("yandex.uz/maps", to_courier[0])
            self.assertIn("https://pizza.test/dashboard/courier/", to_courier[0])

            # 2) Kuryer panelida paydo bo'ldi
            self.client.force_login(self.courier)
            feed = self.client.get(reverse("dashboard:courier_feed")).json()
            self.assertEqual([o["id"] for o in feed["orders"]], [order.pk])
            self.assertEqual(feed["orders"][0]["phone"], "+998901112233")
            self.assertIn("google_route", feed["orders"][0]["maps"])

            # 3) Har bir qadamda mijozga xabar, kuryer telefoni bilan
            picked = self.act(send, "picked", order)
            self.assertIn("oldi", picked[-1])
            self.assertIn("+998901112299", picked[-1])
            self.assertEqual(len(self.messages_to(send, 555)), 1)  # kuryerga qayta "tayyor, olib keting" bormaydi
            going = self.act(send, "go", order)
            self.assertIn("yo'lda", going[-1])
            self.assertIn("+998901112299", going[-1])
            arrived = self.act(send, "arrived", order)
            self.assertIn("yetib keldi", arrived[-1])
            self.assertIn("+998901112299", arrived[-1])
            done = self.act(send, "delivered", order)
            self.assertIn("✅ Buyurtmangiz yetkazib berildi! Yoqimli ishtaha!", done[-1])
            self.assertIn(f"{delivered_before + 1} ta", done[-1])
            self.assertEqual(len(done), 4)  # har bir qadamga bittadan, takrorlarsiz

        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.DELIVERED)
        self.assertIsNotNone(order.arrived_at)
        self.assertEqual(Order.objects.filter(user=self.customer, status=Order.Status.DELIVERED).count(), delivered_before + 1)

    def test_only_courier_closes_delivery_order(self):
        order = place_order(self.data(), self.customer, now=WED_13)
        order.courier = self.courier
        order.save()
        order.set_status(Order.Status.ON_THE_WAY)
        # Menejer doskasi
        self.client.force_login(self.manager)
        self.client.post(reverse("dashboard:orders"), {"order": order.pk, "action": "status", "status": Order.Status.DELIVERED})
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.ON_THE_WAY)
        # Telegram guruhi: tugma yo'q va servis rad etadi
        self.assertNotIn(f"order:{order.pk}:delivered", json.dumps(telegram.admin_keyboard(order)))
        from bot import services

        ok, _text = async_to_sync(services.change_order_status)(order.pk, "delivered", SimpleNamespace(id=1, username="x", full_name="X"))
        self.assertFalse(ok)
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.ON_THE_WAY)

    def test_pickup_order_can_still_be_closed_by_staff(self):
        order = place_order(self.data(orderType="pickup", location=None), self.customer, now=WED_13)
        # Holatlar ketma-ket: Tayyor bo'lgach xodim "Yetkazildi" bilan yopadi
        self.assertNotIn(f"order:{order.pk}:delivered", json.dumps(telegram.admin_keyboard(order)))
        order.set_status(Order.Status.READY)
        self.assertIn(f"order:{order.pk}:delivered", json.dumps(telegram.admin_keyboard(order)))


@override_settings(TELEGRAM_BOT_TOKEN="test-token", TELEGRAM_COURIER_BOT_TOKEN="courier-token", TELEGRAM_ADMIN_CHAT_ID="-100")
class CourierBotLoginTests(CheckoutBase):
    """Kuryer boti: /login <login> <parol> → 📱 raqamni tasdiqlash → menejerga xabar (bot/courier_services.py)."""

    PHONE = "+998901112299"

    def tg(self, tg_id, username=""):
        return SimpleNamespace(id=tg_id, username=username)

    def creds(self, tg_id, login, password):
        from bot import courier_services

        return async_to_sync(courier_services.verify_credentials)(self.tg(tg_id), login, password)

    def confirm(self, tg_id, phone, owner=None, username=""):
        from bot import courier_services

        return async_to_sync(courier_services.confirm_phone)(self.tg(tg_id, username), self.courier.pk, owner or tg_id, phone)

    def setUp(self):
        super().setUp()
        from django.core.cache import cache

        cache.clear()
        self.courier = User.objects.create_user("kur1", password="Kuryer-Parol-1", role=User.Role.COURIER, branch=self.branch,
                                                phone=self.PHONE, first_name="Sardor")
        self.manager = User.objects.create_user("mgr", password="x", role=User.Role.MANAGER, branch=self.branch, telegram_id=4242)
        p = mock.patch.object(telegram, "run_in_background", side_effect=lambda fn, *a: fn(*a))
        p.start()
        self.addCleanup(p.stop)
        self.send = mock.patch.object(telegram, "send_message").start()
        self.addCleanup(mock.patch.stopall)

    def test_password_alone_does_not_link(self):
        self.assertEqual(self.creds(777, "kur1", "Kuryer-Parol-1").pk, self.courier.pk)
        self.courier.refresh_from_db()
        self.assertIsNone(self.courier.courier_tg_id)

    def test_matching_phone_links_and_notifies_manager(self):
        res = self.confirm(777, "998901112299", username="sardor")
        self.assertTrue(res.new_device)
        self.courier.refresh_from_db()
        self.assertEqual((self.courier.courier_tg_id, self.courier.telegram_id, self.courier.is_online), (777, None, False))
        chats = [c.args[0] for c in self.send.call_args_list]
        self.assertEqual(chats, ["-100", 4242])  # adminlar guruhi + filial menejeri
        text, buttons = self.send.call_args_list[0].args[1], self.send.call_args_list[0].kwargs["buttons"]
        self.assertIn("Sardor", text)
        self.assertIn("@sardor", text)
        self.assertEqual(buttons[0]["callback_data"], f"ckick:{self.courier.pk}:777")
        # Shu Telegramdan qayta kirish — yangi qurilma emas, menejerga qayta xabar yo'q
        self.send.reset_mock()
        self.assertFalse(self.confirm(777, self.PHONE).new_device)
        self.send.assert_not_called()

    def test_mismatched_or_foreign_phone_is_rejected(self):
        from bot import courier_services

        with self.assertRaisesMessage(courier_services.StaffLinkError, "mos kelmadi"):
            self.confirm(777, "+998909999999")
        with self.assertRaisesMessage(courier_services.StaffLinkError, "o'zingizning raqamingizni"):
            self.confirm(777, self.PHONE, owner=888)  # birovning kontakti
        self.courier.refresh_from_db()
        self.assertIsNone(self.courier.courier_tg_id)
        self.send.assert_not_called()

    def test_courier_without_phone_cannot_link(self):
        from bot import courier_services

        User.objects.filter(pk=self.courier.pk).update(phone=None)
        with self.assertRaisesMessage(courier_services.StaffLinkError, "Menejeringizga"):
            self.confirm(777, self.PHONE)

    def test_wrong_password_and_non_courier_are_rejected(self):
        from bot import courier_services

        with self.assertRaises(courier_services.StaffLinkError):
            self.creds(777, "kur1", "noto'g'ri")
        User.objects.create_user("mgr2", password="Menejer-Parol-1", role=User.Role.MANAGER, branch=self.branch)
        # To'g'ri menejer paroli ham umumiy "noto'g'ri" javob oladi — login-parol to'g'riligi oshkor bo'lmaydi
        with self.assertRaisesMessage(courier_services.StaffLinkError, "noto'g'ri"):
            self.creds(778, "mgr2", "Menejer-Parol-1")

    def test_inactive_courier_gets_generic_error(self):
        from bot import courier_services

        User.objects.filter(pk=self.courier.pk).update(is_active=False)
        with self.assertRaisesMessage(courier_services.StaffLinkError, "noto'g'ri"):
            self.creds(777, "kur1", "Kuryer-Parol-1")

    def test_two_failures_block_telegram(self):
        from bot import courier_services

        self.assertEqual(courier_services.LOGIN_ATTEMPTS, 2)
        for _i in range(2):
            with self.assertRaisesMessage(courier_services.StaffLinkError, "noto'g'ri"):
                self.creds(777, "kur1", "xato")
        with self.assertRaisesMessage(courier_services.StaffLinkError, "Juda ko'p urinish"):
            self.creds(777, "kur1", "Kuryer-Parol-1")

    def test_many_telegram_accounts_cannot_bruteforce_one_login(self):
        from apps.audit.models import AuditLog
        from bot import courier_services

        for tg_id in range(1000, 1000 + courier_services.TARGET_ATTEMPTS):
            with self.assertRaises(courier_services.StaffLinkError):
                self.creds(tg_id, "KUR1", "xato")  # katta-kichik harf farqi ham bitta nishon
        with self.assertRaisesMessage(courier_services.StaffLinkError, "Juda ko'p urinish"):
            self.creds(5000, "kur1", "Kuryer-Parol-1")
        self.assertEqual(
            AuditLog.objects.filter(action=AuditLog.Action.LOGIN_FAILED, object_id=str(self.courier.pk)).count(),
            courier_services.TARGET_ATTEMPTS,
        )

    def test_password_and_phone_failures_share_one_limit(self):
        from bot import courier_services

        for _i in range(courier_services.LOGIN_ATTEMPTS - 1):
            with self.assertRaises(courier_services.StaffLinkError):
                self.creds(777, "kur1", "xato")
        with self.assertRaises(courier_services.StaffLinkError):
            self.confirm(777, "+998909999999")
        with self.assertRaisesMessage(courier_services.StaffLinkError, "Juda ko'p urinish"):
            self.creds(777, "kur1", "Kuryer-Parol-1")  # to'g'ri parol ham — blok vaqtida rad

    def kick(self, presser, *, admin_chat=False, tg_id=777):
        from bot import courier_services

        return async_to_sync(courier_services.kick_courier)(self.courier.pk, tg_id, presser, from_admin_chat=admin_chat)

    def test_manager_kicks_courier(self):
        self.confirm(777, self.PHONE)
        User.objects.filter(pk=self.courier.pk).update(is_online=True)
        other_branch = self.branch.__class__.objects.create(name="Boshqa filial", address="x", latitude=41.2, longitude=69.2)
        User.objects.create_user("mgr_b", password="x", role=User.Role.MANAGER, branch=other_branch, telegram_id=5151)

        self.assertFalse(self.kick(5151).ok)  # boshqa filial menejeri — ruxsat yo'q
        self.assertFalse(self.kick(999999).ok)  # begona
        res = self.kick(4242)
        self.assertTrue(res.ok)
        self.courier.refresh_from_db()
        self.assertEqual((self.courier.courier_tg_id, self.courier.is_online), (None, False))
        self.assertFalse(self.kick(4242).ok)  # allaqachon uzilgan

    def test_kick_does_not_touch_newer_login(self):
        self.confirm(777, self.PHONE)
        from django.core.cache import cache

        cache.clear()
        self.confirm(778, self.PHONE)  # kuryer keyin boshqa telefonidan kirdi
        self.assertFalse(self.kick(0, admin_chat=True, tg_id=777).ok)  # eski xabardagi tugma
        self.courier.refresh_from_db()
        self.assertEqual(self.courier.courier_tg_id, 778)
        self.assertTrue(self.kick(0, admin_chat=True, tg_id=778).ok)  # adminlar guruhidan — ruxsat

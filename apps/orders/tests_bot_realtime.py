"""
Telegram bot (kuryer boshqaruvi, mijoz ↔ kuryer relay chat), QR chek, WebSocket hodisalari, Eskiz test rejimi.

Bot handler'lari haqiqiy aiogram Dispatcher orqali sinovdan o'tadi: Telegram API o'rniga FakeSession
(yuborilgan so'rovlarni yozib oladi), Django tomonidagi xabarlar (apps.notifications.telegram) — mock.
"""
import json
from datetime import datetime
from unittest import mock

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.base import BaseSession
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import CallbackQuery, Chat, Location, Message, MessageId, Update
from aiogram.types import User as TgUser
from asgiref.sync import async_to_sync
from django.test import override_settings
from django.urls import reverse

from apps.branches.models import CourierLocation
from apps.notifications import telegram

from .models import Order, OrderMessage
from .services import place_order
from .tests import WED_13, CheckoutBase, User

CUSTOMER_TG, COURIER_TG = 111, 555


# ---------------------------------------------------------------- aiogram test jihozlari

class FakeSession(BaseSession):
    """Telegram Bot API o'rniga: so'rovlarni yozib oladi va mos javob qaytaradi."""

    def __init__(self):
        super().__init__()
        self.requests = []

    async def close(self):
        pass

    async def stream_content(self, *args, **kwargs):  # pragma: no cover
        yield b""

    async def make_request(self, bot, method, timeout=None):
        self.requests.append(method)
        name = type(method).__name__
        if name == "CopyMessage":
            return MessageId(message_id=1)
        if name in ("SendMessage", "SendLocation", "EditMessageText"):
            return Message(message_id=1, date=datetime.now(), chat=Chat(id=int(getattr(method, "chat_id", 0) or 1), type="private"))
        return True

    def sent(self, chat_id=None, kind="SendMessage"):
        return [r for r in self.requests if type(r).__name__ == kind and (chat_id is None or r.chat_id == chat_id)]


_DP = {}


def dispatcher(kind: str = "main") -> Dispatcher:
    """Routerlar modul darajasida — Dispatcher bir marta yig'iladi, har testda FSM tozalanadi.
    kind: "main" — asosiy (mijoz) bot, "courier" — alohida kuryer boti (bot/courier_bot.py)."""
    if kind not in _DP:
        if kind == "courier":
            from bot.courier_bot import build_dispatcher

            _DP[kind] = build_dispatcher(storage=MemoryStorage())
        else:
            from bot.handlers import setup_routers
            from bot.middlewares import DbUserMiddleware

            dp = Dispatcher(storage=MemoryStorage())
            dp.message.outer_middleware(DbUserMiddleware())
            dp.include_router(setup_routers())
            _DP[kind] = dp
    _DP[kind].fsm.storage = MemoryStorage()
    return _DP[kind]


@override_settings(TELEGRAM_BOT_TOKEN="test-token", TELEGRAM_COURIER_BOT_TOKEN="courier-token", SITE_URL="https://pizza.test")
class BotTestBase(CheckoutBase):
    def setUp(self):
        super().setUp()
        from django.core.cache import cache

        cache.clear()
        self.courier = User.objects.create_user(
            "courier", password="Kuryer-Parol-1", role=User.Role.COURIER, courier_tg_id=COURIER_TG, branch=self.branch,
            phone="+998901112299", first_name="Sardor",
        )
        self.main_dp = dispatcher("main")
        self.courier_dp = dispatcher("courier")
        self.session = FakeSession()
        # Ikkala bot ham bitta soxta sessiya orqali: kim kimga yozgani chat_id bo'yicha ajratiladi
        self.bot = Bot("42:TEST", session=self.session, default=DefaultBotProperties(parse_mode="HTML"))
        peers = mock.patch("bot.peers.bot_for", side_effect=lambda side, current: self.bot)
        peers.start()
        self._uid = 0
        # Django tomonidagi Telegram xabarlari: fon oqimisiz va tarmoqsiz
        for target, kw in ((telegram, "run_in_background"),):
            p = mock.patch.object(target, kw, side_effect=lambda fn, *a: fn(*a))
            p.start()
            self.addCleanup(p.stop)
        self.send = mock.patch.object(telegram, "send_message").start()
        self.call = mock.patch.object(telegram, "call").start()
        self.addCleanup(mock.patch.stopall)

    # --- update yasash
    def _next(self):
        self._uid += 1
        return self._uid

    def _user(self, tg_id):
        return TgUser(id=tg_id, is_bot=False, first_name="T")

    def _dp(self, tg_id, courier_bot):
        """Kuryer (COURIER_TG) — kuryer botiga, qolganlar — asosiy botga (courier_bot bilan aniq ko'rsatish mumkin)."""
        if courier_bot is None:
            courier_bot = tg_id == COURIER_TG
        return self.courier_dp if courier_bot else self.main_dp

    def feed(self, update: Update, dp):
        with self.captureOnCommitCallbacks(execute=True):
            async_to_sync(dp.feed_update)(self.bot, update)

    def message(self, tg_id, text=None, *, location=None, edited=False, courier_bot=None):
        msg = Message(
            message_id=self._next(), date=datetime.now(), chat=Chat(id=tg_id, type="private"), from_user=self._user(tg_id),
            text=text, location=location,
        )
        self.feed(Update(update_id=self._next(), **{"edited_message" if edited else "message": msg}), self._dp(tg_id, courier_bot))

    def press(self, tg_id, data, *, courier_bot=None):
        msg = Message(message_id=900, date=datetime.now(), chat=Chat(id=tg_id, type="private"), text="card")
        cq = CallbackQuery(id=str(self._next()), from_user=self._user(tg_id), chat_instance="x", data=data, message=msg)
        self.feed(Update(update_id=self._next(), callback_query=cq), self._dp(tg_id, courier_bot))

    def last_text(self, chat_id):
        sent = self.session.sent(chat_id)
        return sent[-1].text if sent else ""

    def keyboard_texts(self, markup) -> list[str]:
        rows = markup.inline_keyboard if hasattr(markup, "inline_keyboard") else markup.keyboard
        return [b.text for row in rows for b in row]

    def assigned_order(self, **extra):
        order = place_order(self.data(**extra), self.customer, now=WED_13)
        Order.objects.filter(pk=order.pk).update(courier=self.courier)
        order.refresh_from_db()
        return order


# ---------------------------------------------------------------- 1. Kuryer boti

COURIER_MENU = ["🟢 Ishni boshlash (Online)", "🔴 Ishni tugatish (Offline)", "📦 Faol buyurtmalarim", "💬 Mijozga yozish", "💰 Bugungi hisobot", "🌐 Til / Язык", "🚪 Chiqish (Logout)"]


class CourierBotTests(BotTestBase):
    def test_start_shows_courier_menu(self):
        self.message(COURIER_TG, "/start")
        kb = self.keyboard_texts(self.session.sent(COURIER_TG)[-1].reply_markup)
        self.assertEqual(kb, COURIER_MENU)

    def share_contact(self, tg_id, phone, owner=None, courier_bot=True):
        from aiogram.types import Contact

        msg = Message(
            message_id=self._next(), date=datetime.now(), chat=Chat(id=tg_id, type="private"), from_user=self._user(tg_id),
            contact=Contact(phone_number=phone, first_name="T", user_id=owner or tg_id),
        )
        self.feed(Update(update_id=self._next(), message=msg), self._dp(tg_id, courier_bot))

    @override_settings(TELEGRAM_ADMIN_CHAT_ID="-100")
    def test_login_flow_password_then_phone_then_manager_can_kick(self):
        new_tg = 555001
        self.message(new_tg, "/start", courier_bot=True)
        self.assertIn("/login", self.session.sent(new_tg)[-2].text)
        self.assertIn("Loginingizni", self.last_text(new_tg))
        # Begona: kuryer tugmasi ishlamaydi
        self.message(new_tg, "🟢 Ishni boshlash (Online)", courier_bot=True)
        self.assertIn("faqat kuryerlar uchun", self.last_text(new_tg))

        self.message(new_tg, "/login courier noto'g'ri", courier_bot=True)
        self.assertIn("noto'g'ri", self.session.sent(new_tg)[-2].text)
        self.assertTrue(self.session.sent(kind="DeleteMessage"))  # parolli xabar o'chirildi

        # 1) To'g'ri login-parol — hali kirmaydi, raqam so'raladi
        deleted = len(self.session.sent(kind="DeleteMessage"))
        self.message(new_tg, "/login courier Kuryer-Parol-1", courier_bot=True)
        self.assertEqual(len(self.session.sent(kind="DeleteMessage")), deleted + 1)
        self.courier.refresh_from_db()
        self.assertEqual(self.courier.courier_tg_id, COURIER_TG)  # o'zgarmadi
        ask = self.session.sent(new_tg)[-1]
        self.assertTrue(ask.reply_markup.keyboard[0][0].request_contact)
        # Raqamni qo'lda yozish qabul qilinmaydi
        self.message(new_tg, "+998901112299", courier_bot=True)
        self.assertIn("tugmasini bosing", self.last_text(new_tg))

        # 2) Mos kelmagan raqam — rad, menejerga xabar yo'q
        self.share_contact(new_tg, "998909999999")
        self.assertIn("mos kelmadi", self.session.sent(new_tg)[-2].text)
        self.courier.refresh_from_db()
        self.assertEqual(self.courier.courier_tg_id, COURIER_TG)

        # 2 ta xato (parol + raqam) — shu Telegram 15 daqiqaga bloklanadi, to'g'ri parol ham qabul qilinmaydi
        self.message(new_tg, "/login courier Kuryer-Parol-1", courier_bot=True)
        self.assertIn("Juda ko'p urinish", self.session.sent(new_tg)[-1].text)
        from django.core.cache import cache

        cache.clear()  # 15 daqiqa o'tdi

        # 3) Qaytadan: to'g'ri raqam — kiradi, adminlar guruhiga "🚫 Chiqarib yuborish" tugmasi bilan xabar
        self.message(new_tg, "/login courier Kuryer-Parol-1", courier_bot=True)
        self.send.reset_mock()
        self.share_contact(new_tg, "998901112299")
        self.courier.refresh_from_db()
        self.assertEqual(self.courier.courier_tg_id, new_tg)
        self.assertIn("Muvaffaqiyatli kirdingiz", self.last_text(new_tg))
        self.assertEqual(self.keyboard_texts(self.session.sent(new_tg)[-1].reply_markup), COURIER_MENU)
        to_admins = [c for c in self.send.call_args_list if c.args[0] == "-100"]
        self.assertEqual(len(to_admins), 1)
        self.assertEqual(to_admins[0].kwargs["buttons"][0]["callback_data"], f"ckick:{self.courier.pk}:{new_tg}")

        # 4) Adminlar guruhida "🚫 Chiqarib yuborish" — kuryer uziladi va xabar oladi
        msg = Message(message_id=901, date=datetime.now(), chat=Chat(id=-100, type="supergroup"), text="kirdi")
        cq = CallbackQuery(id=str(self._next()), from_user=self._user(42), chat_instance="x",
                           data=f"ckick:{self.courier.pk}:{new_tg}", message=msg)
        self.feed(Update(update_id=self._next(), callback_query=cq), self.main_dp)
        self.courier.refresh_from_db()
        self.assertIsNone(self.courier.courier_tg_id)
        self.assertIn("chiqardi", self.last_text(new_tg))
        self.assertIn("Chiqarib yuborildi", self.session.sent(-100, "EditMessageText")[-1].text)

        # Begona odam shaxsiy chatdan bosa olmaydi
        self.courier.courier_tg_id = new_tg
        self.courier.save()
        self.press(31337, f"ckick:{self.courier.pk}:{new_tg}", courier_bot=False)
        self.assertIn("Ruxsat yo'q", self.session.sent(kind="AnswerCallbackQuery")[-1].text)
        self.courier.refresh_from_db()
        self.assertEqual(self.courier.courier_tg_id, new_tg)

    def test_logout(self):
        self.message(COURIER_TG, "/logout")
        self.courier.refresh_from_db()
        self.assertIsNone(self.courier.courier_tg_id)

    def test_logout_button(self):
        self.message(COURIER_TG, "🚪 Chiqish (Logout)")
        self.courier.refresh_from_db()
        self.assertIsNone(self.courier.courier_tg_id)

    def test_step_by_step_login_deletes_password(self):
        new_tg = 555002
        self.message(new_tg, "/start", courier_bot=True)
        self.assertIn("Loginingizni", self.last_text(new_tg))
        self.message(new_tg, "courier", courier_bot=True)
        self.assertIn("parolingizni", self.last_text(new_tg))
        deleted = len(self.session.sent(kind="DeleteMessage"))
        self.message(new_tg, "noto'g'ri", courier_bot=True)
        self.assertEqual(len(self.session.sent(kind="DeleteMessage")), deleted + 1)
        self.assertIn("Loginingizni", self.last_text(new_tg))  # xato — qaytadan login so'raladi
        self.message(new_tg, "courier", courier_bot=True)
        self.message(new_tg, "Kuryer-Parol-1", courier_bot=True)
        self.assertEqual(len(self.session.sent(kind="DeleteMessage")), deleted + 2)
        self.assertTrue(self.session.sent(new_tg)[-1].reply_markup.keyboard[0][0].request_contact)
        self.share_contact(new_tg, "998901112299")
        self.courier.refresh_from_db()
        self.assertEqual(self.courier.courier_tg_id, new_tg)
        self.assertIn("Muvaffaqiyatli kirdingiz", self.last_text(new_tg))

    def test_slash_commands(self):
        self.message(COURIER_TG, "/online")
        self.assertTrue(self.session.sent(COURIER_TG)[-1].reply_markup.keyboard[0][0].request_location)
        self.message(COURIER_TG, "/report")
        self.assertIn("Bugungi hisobot", self.last_text(COURIER_TG))
        self.message(COURIER_TG, "/offline")
        self.assertIn("Offline", self.last_text(COURIER_TG))

    def test_main_bot_has_no_courier_features(self):
        """Asosiy botda kuryer oddiy mijoz: kuryer menyusi va tugmalari yo'q."""
        self.message(COURIER_TG, "/start", courier_bot=False)
        kb = self.keyboard_texts(self.session.sent(COURIER_TG)[-1].reply_markup)
        self.assertNotIn("🟢 Ishni boshlash (Online)", kb)
        self.assertIn("📦 Mening buyurtmalarim", kb)
        self.message(COURIER_TG, "🟢 Ishni boshlash (Online)", courier_bot=False)
        self.assertIn("tugmalardan birini tanlang", self.last_text(COURIER_TG))
        self.courier.refresh_from_db()
        self.assertFalse(self.courier.is_online)
        self.assertIsNone(self.courier.telegram_id)  # ish hisobi asosiy botga ulanmadi (alohida mijoz profili)

    def test_online_asks_location_and_updates_coordinates(self):
        self.message(COURIER_TG, "🟢 Ishni boshlash (Online)")
        req = self.session.sent(COURIER_TG)[-1]
        self.assertTrue(req.reply_markup.keyboard[0][0].request_location)
        self.courier.refresh_from_db()
        self.assertFalse(self.courier.is_online)

        self.message(COURIER_TG, location=Location(latitude=41.311, longitude=69.279, horizontal_accuracy=12))
        self.courier.refresh_from_db()
        self.assertTrue(self.courier.is_online)
        loc = CourierLocation.objects.get(courier_id=self.courier.pk)
        self.assertEqual((float(loc.latitude), float(loc.longitude), loc.accuracy), (41.311, 69.279, 12))
        self.assertIn("Online", self.last_text(COURIER_TG))

        # Jonli lokatsiya: tahrirlangan xabar — koordinata jim yangilanadi
        self.message(COURIER_TG, location=Location(latitude=41.4, longitude=69.3, live_period=3600), edited=True)
        loc.refresh_from_db()
        self.assertEqual(float(loc.latitude), 41.4)

        self.message(COURIER_TG, "🔴 Ishni tugatish (Offline)")
        self.courier.refresh_from_db()
        self.assertFalse(self.courier.is_online)

    def test_online_requires_branch(self):
        self.courier.branch = None
        self.courier.save()
        self.message(COURIER_TG, "🟢 Ishni boshlash (Online)")
        self.assertIn("filialga biriktirilmagansiz", self.last_text(COURIER_TG))

    def test_sequential_buttons_change_status_and_notify_customer(self):
        order = self.assigned_order()
        self.message(COURIER_TG, "📦 Faol buyurtmalarim")
        card = [r for r in self.session.sent(COURIER_TG) if "+998901112233" in r.text][0]  # mijoz telefoni
        self.assertIn("📦 Oldim", self.keyboard_texts(card.reply_markup))
        self.assertNotIn("🛵 Yo'ldaman", self.keyboard_texts(card.reply_markup))
        self.assertIn("To'lov turi", card.text)
        self.assertTrue(self.session.sent(COURIER_TG, "SendLocation"))  # xarita lokatsiyasi

        expected = [("picked", "🛵 Yo'ldaman", "oldi"), ("go", "📍 Keldim", "yo'lda"), ("arrived", "✅ Yetkazib berildi", "yetib keldi")]
        for action, next_button, customer_word in expected:
            self.send.reset_mock()
            self.press(COURIER_TG, f"cour:{order.pk}:{action}")
            edit = self.session.sent(COURIER_TG, "EditMessageText")[-1]
            self.assertIn(next_button, self.keyboard_texts(edit.reply_markup))
            to_customer = [c for c in self.send.call_args_list if c.args[0] == CUSTOMER_TG]
            self.assertIn(customer_word, to_customer[-1].args[1])
            self.assertIn("+998901112299", to_customer[-1].args[1])  # kuryer telefoni
            self.assertNotEqual(to_customer[-1].kwargs.get("bot"), "courier")  # mijozga — asosiy bot

        self.press(COURIER_TG, f"cour:{order.pk}:delivered")
        self.assertIn("4 xonali yetkazish kodini", self.last_text(COURIER_TG))  # avval mijozdan kod
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.ON_THE_WAY)
        self.message(COURIER_TG, "0000" if order.delivery_code != "0000" else "1111")
        self.assertIn("❗", self.last_text(COURIER_TG))  # noto'g'ri kod — yana so'raladi
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.ON_THE_WAY)
        self.message(COURIER_TG, order.delivery_code)
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.DELIVERED)
        edit = self.session.sent(COURIER_TG, "EditMessageText")[-1]
        self.assertIn("Yetkazib berildi", edit.text)
        self.assertNotIn("cour:", json.dumps(edit.reply_markup.model_dump() if edit.reply_markup else {}))

    def test_step_on_foreign_order_is_rejected(self):
        order = place_order(self.data(), self.customer, now=WED_13)  # kuryer biriktirilmagan
        self.press(COURIER_TG, f"cour:{order.pk}:picked")
        answer = self.session.sent(kind="AnswerCallbackQuery")[-1]
        self.assertIn("biriktirilmagan", answer.text)
        order.refresh_from_db()
        self.assertIsNone(order.picked_up_at)

    def test_today_report(self):
        order = self.assigned_order()
        order.set_status(Order.Status.ON_THE_WAY)
        order.set_status(Order.Status.DELIVERED)
        self.message(COURIER_TG, "💰 Bugungi hisobot")
        text = self.last_text(COURIER_TG)
        self.assertIn("Yetkazilgan buyurtmalar: <b>1 ta</b>", text)
        self.assertIn("Kassaga topshirilishi kerak", text)  # naqd to'lov

    def test_write_to_customer_button(self):
        order = self.assigned_order()
        self.message(COURIER_TG, "💬 Mijozga yozish")
        self.assertIn(f"chat:{order.pk}", json.dumps(self.session.sent(COURIER_TG)[-1].reply_markup.model_dump()))


# ---------------------------------------------------------------- 2. Relay chat (mijoz — asosiy bot, kuryer — kuryer boti)

class RelayChatTests(BotTestBase):
    def test_customer_and_courier_chat_until_delivered(self):
        order = self.assigned_order()
        # Mijozdagi tugma: "📦 Mening buyurtmalarim" ostida
        self.message(CUSTOMER_TG, "📦 Mening buyurtmalarim")
        self.assertIn(f"chat:{order.pk}", json.dumps(self.session.sent(CUSTOMER_TG)[-1].reply_markup.model_dump()))

        # Kuryer → mijoz
        self.press(COURIER_TG, f"chat:{order.pk}")
        self.message(COURIER_TG, "Domofon kodi nechi?")
        relayed = self.session.sent(CUSTOMER_TG)[-1]
        self.assertIn("Kuryerdan xabar", relayed.text)
        self.assertIn("Domofon kodi nechi?", relayed.text)
        self.assertIn(f"chat:{order.pk}", json.dumps(relayed.reply_markup.model_dump()))  # "💬 Javob yozish"

        # Mijoz → kuryer: matn va lokatsiya
        self.press(CUSTOMER_TG, f"chat:{order.pk}")
        self.message(CUSTOMER_TG, "45-uy, 2-pod'ezd <b>")
        self.assertIn("Mijozdan xabar", self.last_text(COURIER_TG))
        self.assertIn("45-uy, 2-pod'ezd &lt;b&gt;", self.last_text(COURIER_TG))  # HTML xavfsiz
        self.message(CUSTOMER_TG, location=Location(latitude=41.3, longitude=69.2))
        self.assertTrue(self.session.sent(COURIER_TG, "SendLocation"))

        msgs = list(OrderMessage.objects.filter(order=order).values_list("sender", "kind"))
        self.assertEqual(msgs, [("courier", "text"), ("customer", "text"), ("customer", "location")])

        # Yetkazildi → chat yopiladi
        order.set_status(Order.Status.ON_THE_WAY)
        order.set_status(Order.Status.DELIVERED)
        before = len(self.session.sent(COURIER_TG))
        self.message(CUSTOMER_TG, "Rahmat!")
        self.assertIn("chat yopildi", self.last_text(CUSTOMER_TG))
        self.assertEqual(len(self.session.sent(COURIER_TG)), before)  # kuryerga bormadi
        self.assertEqual(OrderMessage.objects.filter(order=order).count(), 3)
        # Chat rejimidan chiqdi: keyingi xabar oddiy menyuga tushadi
        self.message(CUSTOMER_TG, "salom")
        self.assertIn("tugmalardan birini tanlang", self.last_text(CUSTOMER_TG))

    def test_media_is_reuploaded_to_other_bot(self):
        """Fayl ID faqat o'z botida amal qiladi: rasm kuryer botidan yuklab olinib, asosiy bot orqali qayta yuboriladi."""
        import io

        from aiogram.types import PhotoSize

        from bot.handlers.chat import relay_media

        src, dst = mock.MagicMock(), mock.MagicMock()
        src.download = mock.AsyncMock(return_value=io.BytesIO(b"jpeg"))
        dst.send_photo = mock.AsyncMock()
        msg = mock.MagicMock(spec=["bot", "photo", "caption", "voice", "video", "video_note", "audio", "document"])
        msg.bot, msg.caption = src, "eshik"
        msg.photo = [PhotoSize(file_id="small", file_unique_id="s", width=1, height=1),
                     PhotoSize(file_id="big", file_unique_id="b", width=9, height=9)]
        msg.voice = msg.video = msg.video_note = msg.audio = msg.document = None
        async_to_sync(relay_media)(msg, dst, CUSTOMER_TG)
        src.download.assert_awaited_once_with("big")
        args, kwargs = dst.send_photo.await_args
        self.assertEqual((args[0], args[1].data, kwargs["caption"]), (CUSTOMER_TG, b"jpeg", "eshik"))

    def test_sides_cannot_be_swapped(self):
        """Kuryer asosiy botdan (mijoz sifatida) o'z buyurtmasi chatiga kira olmaydi va aksincha."""
        order = self.assigned_order()
        self.press(COURIER_TG, f"chat:{order.pk}", courier_bot=False)
        self.assertIn("tegishli emas", self.session.sent(kind="AnswerCallbackQuery")[-1].text)
        self.press(CUSTOMER_TG, f"chat:{order.pk}", courier_bot=True)
        self.assertIn("tegishli emas", self.session.sent(kind="AnswerCallbackQuery")[-1].text)

    def test_stranger_cannot_open_chat(self):
        order = self.assigned_order()
        User.objects.create_user("other", password="x", telegram_id=777)
        self.press(777, f"chat:{order.pk}")
        self.assertIn("tegishli emas", self.session.sent(kind="AnswerCallbackQuery")[-1].text)
        self.message(777, "salom")
        self.assertFalse(OrderMessage.objects.exists())

    def test_customer_without_telegram_gets_phone_instead(self):
        order = self.assigned_order()
        Order.objects.filter(pk=order.pk).update(telegram_chat_id=None)
        User.objects.filter(pk=self.customer.pk).update(telegram_id=None)
        self.press(COURIER_TG, f"chat:{order.pk}")
        self.assertIn("+998901112233", self.session.sent(kind="AnswerCallbackQuery")[-1].text)

    def test_status_messages_carry_chat_button(self):
        order = self.assigned_order()
        order = telegram._load(order.pk)
        self.assertIn(f"chat:{order.pk}", json.dumps(telegram.track_keyboard(order)))
        keys = [b.get("callback_data") for row in telegram.courier_keyboard(order) for b in row]
        self.assertEqual(keys[-2:], [f"cour:{order.pk}:picked", f"chat:{order.pk}"])


# ---------------------------------------------------------------- 3. QR chek

class ReceiptTests(CheckoutBase):
    def setUp(self):
        super().setUp()
        self.order = place_order(self.data(), self.customer, now=WED_13)
        self.cook = User.objects.create_user("cook", password="x", role=User.Role.COOK, branch=self.branch)

    def test_kitchen_prints_receipt_with_qr(self):
        self.client.force_login(self.cook)
        res = self.client.get(reverse("dashboard:receipt", args=[self.order.pk]) + "?print=1")
        self.assertEqual(res.status_code, 200)
        html = res.content.decode()
        self.assertEqual(html.count("<svg"), 2)  # kuzatish + kuryer marshruti
        self.assertIn(f"#{self.order.pk}", html)
        self.assertIn("window.print()", html)
        self.assertIn("Pepperoni", html)

    def test_access_rules(self):
        url = reverse("dashboard:receipt", args=[self.order.pk])
        self.client.force_login(self.customer)
        self.assertEqual(self.client.get(url).status_code, 403)
        courier = User.objects.create_user("c2", password="x", role=User.Role.COURIER, branch=self.branch)
        self.client.force_login(courier)
        self.assertEqual(self.client.get(url).status_code, 404)  # boshqa kuryerning buyurtmasi
        Order.objects.filter(pk=self.order.pk).update(courier=courier)
        self.assertEqual(self.client.get(url).status_code, 200)


# ---------------------------------------------------------------- 4. WebSocket

class WebSocketTests(CheckoutBase):
    def setUp(self):
        super().setUp()
        # channels.database_sync_to_async har chaqiruvda close_old_connections() qiladi; TestCase tranzaksiyasi ichida
        # (autocommit o'chiq) bu PostgreSQL ulanishini yopib qo'yadi (SQLite xotira bazasini Django yopmaydi).
        patcher = mock.patch("channels.db.close_old_connections")
        patcher.start()
        self.addCleanup(patcher.stop)

    def connect(self, user):
        from channels.testing import WebsocketCommunicator

        from apps.dashboard.consumers import StaffConsumer

        comm = WebsocketCommunicator(StaffConsumer.as_asgi(), "/ws/staff/")
        comm.scope["user"] = user
        return comm

    def test_kitchen_gets_new_order_and_status_events(self):
        from asgiref.sync import sync_to_async

        cook = User.objects.create_user("cook", password="x", role=User.Role.COOK, branch=self.branch)

        def place():
            with self.captureOnCommitCallbacks(execute=True):
                return place_order(self.data(), self.customer, now=WED_13)

        def cooking(order):
            with self.captureOnCommitCallbacks(execute=True):
                order.set_status(Order.Status.COOKING)

        async def run():  # bitta event loop: ulanish → yangi buyurtma → holat o'zgarishi
            comm = self.connect(cook)
            connected, _ = await comm.connect()
            self.assertTrue(connected)
            self.assertEqual((await comm.receive_json_from())["type"], "hello")
            order = await sync_to_async(place)()
            new = await comm.receive_json_from()
            await sync_to_async(cooking)(order)
            status = await comm.receive_json_from()
            await comm.disconnect()
            return order, new, status

        order, new, status = async_to_sync(run)()
        self.assertEqual((new["type"], new["event"], new["order"]), ("order", "new", order.pk))
        self.assertEqual((status["event"], status["status"]), ("status", "cooking"))

    def test_foreign_origin_is_rejected(self):
        cook = User.objects.create_user("cook", password="x", role=User.Role.COOK, branch=self.branch)

        async def run(origin):
            comm = self.connect(cook)
            comm.scope["headers"] = [(b"host", b"pizza.test"), (b"origin", origin)]
            connected, code = await comm.connect()
            if connected:
                await comm.disconnect()
            return connected, code

        self.assertEqual(async_to_sync(run)(b"https://evil.example"), (False, 4403))
        self.assertTrue(async_to_sync(run)(b"https://pizza.test")[0])

    def test_customer_and_anonymous_are_rejected(self):
        from django.contrib.auth.models import AnonymousUser

        for user in (self.customer, AnonymousUser()):
            async def run(u=user):
                comm = self.connect(u)
                connected, code = await comm.connect()
                return connected, code

            connected, code = async_to_sync(run)()
            self.assertFalse(connected)
            self.assertEqual(code, 4403)


# ---------------------------------------------------------------- 5. Eskiz test rejimi va baza sozlamasi

class EskizTestModeTests(CheckoutBase):
    @override_settings(SMS_BACKEND="eskiz", ESKIZ_TEST_MODE=True, ESKIZ_EMAIL="a@b.uz", ESKIZ_PASSWORD="p", DEBUG=False)
    def test_test_mode_sends_eskiz_test_text_and_shows_code(self):
        from django.core.cache import cache

        from apps.accounts.otp import check_code, send_code

        cache.clear()
        login = mock.Mock(ok=True, status_code=200)
        login.json.return_value = {"data": {"token": "T"}}
        sent = mock.Mock(ok=True, status_code=200)
        with mock.patch("apps.notifications.sms.requests.post", side_effect=[login, sent]) as post_:
            res = send_code("+998901112233", "1.2.3.4")
        self.assertTrue(res["ok"])
        self.assertEqual(post_.call_args_list[1].kwargs["data"]["message"], "Bu Eskiz dan test")
        self.assertEqual(len(res["debugCode"]), 4)
        self.assertIsNone(check_code("+998901112233", res["debugCode"]))

    @override_settings(SMS_BACKEND="eskiz", ESKIZ_TEST_MODE=False, ESKIZ_EMAIL="a@b.uz", ESKIZ_PASSWORD="p", DEBUG=False)
    def test_live_mode_sends_real_code_and_hides_it(self):
        from django.core.cache import cache

        from apps.accounts.otp import send_code

        cache.clear()
        login = mock.Mock(ok=True, status_code=200)
        login.json.return_value = {"data": {"token": "T"}}
        with mock.patch("apps.notifications.sms.requests.post", side_effect=[login, mock.Mock(ok=True, status_code=200)]) as post_:
            res = send_code("+998901112233", "1.2.3.4")
        self.assertNotIn("debugCode", res)
        self.assertRegex(post_.call_args_list[1].kwargs["data"]["message"], r"\d{4}")

    def test_database_url_switches_between_sqlite_and_postgres(self):
        from config import settings as cfg

        with mock.patch.dict("os.environ", {"DATABASE_URL": "postgres://u:p@db:5432/pizzashop"}):
            pg = cfg.database("DATABASE_URL", "db.sqlite3")
        self.assertEqual((pg["ENGINE"], pg["NAME"], pg["HOST"]), ("django.db.backends.postgresql", "pizzashop", "db"))
        self.assertTrue(pg["CONN_HEALTH_CHECKS"])
        with mock.patch.dict("os.environ", {"DATABASE_URL": ""}):
            lite = cfg.database("DATABASE_URL", "db.sqlite3")
        self.assertEqual(lite["ENGINE"], "django.db.backends.sqlite3")


class SiteTelegramLoginBotTests(BotTestBase):
    """Saytdagi "Telegram orqali kirish": /start login_<token> → raqam ulashiladi → token tayyor (sayt kiradi)."""

    share_contact = CourierBotTests.share_contact

    def test_new_customer_shares_contact_and_site_token_completes(self):
        from apps.accounts import telegram_link

        token = "tok123"
        from django.core.cache import cache

        cache.set(f"tglink:{token}", {"user": None}, timeout=600)
        tg = 777001
        self.message(tg, f"/start login_{token}", courier_bot=False)
        self.assertTrue(self.session.sent(tg)[-1].reply_markup.keyboard[0][0].request_contact)
        self.assertTrue(telegram_link.is_pending(token))
        self.share_contact(tg, "998907770011", courier_bot=False)
        self.assertIn("Saytga qayting", self.last_text(tg))
        user = User.objects.get(telegram_id=tg)
        self.assertEqual(cache.get(f"tglink:{token}"), {"user": user.pk})

    def test_expired_link(self):
        tg = 777002
        self.message(tg, "/start login_nope", courier_bot=False)
        self.assertIn("eskirgan", self.last_text(tg))

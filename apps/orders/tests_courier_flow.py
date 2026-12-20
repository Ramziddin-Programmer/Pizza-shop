"""
Kuryer boti yaxshilanishlari: buyurtmani qabul qilish / rad etish (vaqt tugasa — keyingi kuryer), yetkazish kodi,
manzildan uzoqda "Yetkazildi", lokatsiyasi yangilanmagan kuryer Offline, jonli lokatsiya eslatmasi,
bir yo'nalishdagi buyurtmalarni birga berish, kuryer chatidagi mijoz ma'lumotini tozalash, ruscha bot, smena yakuni.
"""
from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from apps.audit.models import AuditLog
from apps.branches.models import CourierLocation, CourierShift
from apps.branches.services import (
    assign_courier, auto_assign, expire_unaccepted, mark_stale_couriers_offline, remind_live_location,
)
from apps.notifications import telegram
from bot import courier_i18n

from .models import Order
from .services import place_order
from .tests import NEAR, WED_13, CheckoutBase, User
from .tests_bot_realtime import COURIER_TG, BotTestBase


class FlowBase(CheckoutBase):
    def setUp(self):
        super().setUp()
        self.a = self.courier("a")
        self.b = self.courier("b")
        self.staff = mock.patch.object(telegram, "notify_branch_staff").start()
        self.notice = mock.patch.object(telegram, "notify_courier_text").start()
        self.addCleanup(mock.patch.stopall)

    def courier(self, name, km_from_kitchen=0.0):
        c = User.objects.create_user(name, password="x", role=User.Role.COURIER, branch=self.branch, is_online=True,
                                     online_changed_at=timezone.now())
        self.gps(c, lat=Decimal("41.311081") + Decimal(str(km_from_kitchen / 111)))
        return c

    def order(self, **extra):
        order = place_order(self.data(**extra), self.customer, now=WED_13)
        order.refresh_from_db()
        return order


class AcceptDeclineTests(FlowBase):
    def test_new_order_waits_for_acceptance_and_decline_passes_it_on(self):
        order = self.order()
        first = order.courier
        self.assertIsNotNone(first)
        self.assertIsNotNone(order.courier_assigned_at)
        self.assertTrue(telegram.awaiting_accept(order))
        texts = [b["text"] for row in telegram.courier_keyboard(order) for b in row]
        self.assertIn("✅ Qabul qilaman", texts)
        self.assertNotIn("📦 Oldim", texts)  # avval qabul qilish

        self.client.force_login(first)
        res = self.client.post(reverse("dashboard:courier_action"), {"action": "decline", "order": order.pk},
                               content_type="application/json")
        self.assertEqual(res.status_code, 200, res.content)
        order.refresh_from_db()
        second = self.b if first == self.a else self.a
        self.assertEqual(order.courier, second)  # keyingi bo'sh kuryer
        self.assertEqual(order.declined_couriers, [first.pk])

        # Ikkinchisi ham rad etdi — rad etganlarga qayta tushmaydi, menejerga xabar
        self.client.force_login(second)
        self.client.post(reverse("dashboard:courier_action"), {"action": "decline", "order": order.pk},
                         content_type="application/json")
        order.refresh_from_db()
        self.assertIsNone(order.courier)
        self.assertIn("kuryersiz qoldi", self.staff.call_args.args[1])
        self.assertIsNone(auto_assign(order))
        # Menejer qo'lda baribir biriktira oladi
        self.assertIsNone(assign_courier(order, first, None))

    def test_accept_then_picked_up_order_cannot_be_declined(self):
        order = self.order()
        courier = order.courier
        self.client.force_login(courier)
        url = reverse("dashboard:courier_action")
        self.assertEqual(self.client.post(url, {"action": "accept", "order": order.pk}, content_type="application/json").status_code, 200)
        order.refresh_from_db()
        self.assertIsNotNone(order.courier_accepted_at)
        self.assertFalse(telegram.awaiting_accept(order))
        self.client.post(url, {"action": "picked", "order": order.pk}, content_type="application/json")
        res = self.client.post(url, {"action": "decline", "order": order.pk}, content_type="application/json")
        self.assertEqual(res.status_code, 409)
        order.refresh_from_db()
        self.assertEqual(order.courier, courier)

    @override_settings(COURIER_ACCEPT_TIMEOUT_MINUTES=3)
    def test_no_answer_in_time_moves_order_to_next_courier(self):
        order = self.order()
        first = order.courier
        self.assertEqual(expire_unaccepted(), 0)  # vaqt hali tugamagan
        Order.objects.filter(pk=order.pk).update(courier_assigned_at=timezone.now() - timedelta(minutes=4))
        self.assertEqual(expire_unaccepted(), 1)
        order.refresh_from_db()
        self.assertNotEqual(order.courier, first)
        self.assertIsNotNone(order.courier)
        self.notice.assert_called_with(first.pk, "accept_timeout", order_id=order.pk)
        self.assertTrue(AuditLog.objects.filter(note="Kuryer javob bermadi").exists())

    def test_step_counts_as_acceptance(self):
        order = self.order()
        self.client.force_login(order.courier)
        self.client.post(reverse("dashboard:courier_action"), {"action": "picked", "order": order.pk},
                         content_type="application/json")
        order.refresh_from_db()
        self.assertIsNotNone(order.courier_accepted_at)
        Order.objects.filter(pk=order.pk).update(courier_assigned_at=timezone.now() - timedelta(hours=1))
        self.assertEqual(expire_unaccepted(), 0)


class DeliveryCodeTests(FlowBase):
    def on_the_way(self):
        order = self.order()
        courier = order.courier
        order.set_status(Order.Status.ON_THE_WAY)
        self.client.force_login(courier)
        return order, courier

    def deliver(self, order, code):
        return self.client.post(reverse("dashboard:courier_action"), {"action": "delivered", "order": order.pk, "code": code},
                                content_type="application/json")

    def test_code_is_generated_and_shown_only_to_the_owner(self):
        order = self.order()
        self.assertRegex(order.delivery_code, r"^\d{4}$")
        self.assertIn(order.delivery_code, telegram.delivery_code_line(order))
        self.client.force_login(self.customer)
        self.assertContains(self.client.get(reverse("orders:track", args=[order.public_id])), order.delivery_code)
        pickup = self.order(orderType="pickup", location=None, branchId=self.branch.pk)
        self.assertEqual(pickup.delivery_code, "")

    @override_settings(DELIVERY_CODE_MAX_ATTEMPTS=3)
    def test_wrong_code_is_refused_and_attempts_are_limited(self):
        order, _courier = self.on_the_way()
        wrong = "0000" if order.delivery_code != "0000" else "1111"
        self.assertEqual(self.deliver(order, "").status_code, 409)
        res = self.deliver(order, wrong)
        self.assertEqual(res.status_code, 409)
        self.assertIn("Attempts left: 2", res.json()["error"])
        self.deliver(order, wrong)
        self.deliver(order, wrong)
        self.assertIn("xato kiritdi", self.staff.call_args.args[1])
        res = self.deliver(order, order.delivery_code)  # bloklangan — hatto to'g'ri kod ham
        self.assertEqual(res.status_code, 409)
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.ON_THE_WAY)

    def test_right_code_delivers(self):
        order, _courier = self.on_the_way()
        self.assertEqual(self.deliver(order, f" {order.delivery_code} ").status_code, 200)
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.DELIVERED)

    @override_settings(DELIVERY_CODE_REQUIRED=False)
    def test_code_can_be_switched_off(self):
        order, _courier = self.on_the_way()
        self.assertEqual(self.deliver(order, "").status_code, 200)

    @override_settings(DELIVERY_MAX_DISTANCE_M=300)
    def test_delivered_far_from_address_warns_manager(self):
        order, courier = self.on_the_way()
        self.gps(courier)  # filialda turibdi — mijoz ~1.6 km uzoqda
        self.deliver(order, order.delivery_code)
        log = AuditLog.objects.filter(note__contains="uzoqda bosildi").first()
        self.assertIsNotNone(log)
        self.assertIn("m</b> uzoqda bosdi", self.staff.call_args.args[1])

    def test_delivered_at_the_address_is_quiet(self):
        order, courier = self.on_the_way()
        self.gps(courier, lat=Decimal(str(NEAR["lat"])), lng=Decimal(str(NEAR["lng"])))
        self.deliver(order, order.delivery_code)
        self.assertFalse(AuditLog.objects.filter(note__contains="uzoqda bosildi").exists())


class PresenceTests(FlowBase):
    @override_settings(COURIER_STALE_MINUTES=30)
    def test_stale_courier_goes_offline_and_is_told(self):
        old = timezone.now() - timedelta(hours=1)
        User.objects.filter(pk=self.a.pk).update(online_changed_at=old)
        CourierLocation.objects.filter(courier=self.a).update(updated_at=old)
        CourierShift.objects.create(courier=self.a, branch=self.branch, started_at=old)
        # b: jonli lokatsiya hali amal qiladi (turgan joyida yangilanish kelmasligi mumkin) — tegilmaydi
        User.objects.filter(pk=self.b.pk).update(online_changed_at=old)
        CourierLocation.objects.filter(courier=self.b).update(updated_at=old, live_until=timezone.now() + timedelta(hours=2))
        self.assertEqual(mark_stale_couriers_offline(), 1)
        self.a.refresh_from_db()
        self.b.refresh_from_db()
        self.assertFalse(self.a.is_online)
        self.assertTrue(self.b.is_online)
        shift = CourierShift.objects.get(courier=self.a)
        self.assertEqual(shift.end_reason, CourierShift.EndReason.SYSTEM)
        self.notice.assert_called_with(self.a.pk, "stale_offline")

    @override_settings(LIVE_LOCATION_REMIND_MINUTES=10)
    def test_live_location_reminder_is_sent_once(self):
        CourierLocation.objects.filter(courier=self.a).update(live_until=timezone.now() + timedelta(minutes=7))
        self.assertEqual(remind_live_location(), 1)
        self.assertEqual(self.notice.call_args.args[:2], (self.a.pk, "live_ending"))
        self.assertEqual(remind_live_location(), 0)


class BatchingTests(FlowBase):
    def setUp(self):
        super().setUp()
        User.objects.filter(pk=self.b.pk).update(is_online=False)

    @override_settings(COURIER_BATCH_MAX=2, COURIER_BATCH_RADIUS_KM=1.5)
    def test_second_order_on_the_same_route_goes_to_the_same_courier(self):
        first = self.order()
        self.assertEqual(first.courier, self.a)
        second = self.order()
        self.assertEqual(second.courier, self.a)  # bo'sh kuryer yo'q, manzil yaqin, birinchisi hali olinmagan
        third = self.order()
        self.assertIsNone(third.courier)  # limit: 2 ta

    @override_settings(COURIER_BATCH_MAX=2, COURIER_BATCH_RADIUS_KM=1.5)
    def test_far_address_or_picked_up_order_is_not_batched(self):
        first = self.order()
        far = self.order(location={"lat": 41.29, "lng": 69.21, "address": "Boshqa tomon"})  # ~4 km narida
        self.assertIsNone(far.courier)
        Order.objects.filter(pk=first.pk).update(picked_up_at=timezone.now())
        near = self.order()
        self.assertIsNone(near.courier)  # kuryer allaqachon yo'lga chiqqan


class MessageCleanupTests(FlowBase):
    @override_settings(TELEGRAM_COURIER_BOT_TOKEN="courier-token")
    def test_card_is_replaced_and_location_deleted_when_order_closes(self):
        order = self.order()
        telegram.record_courier_message(order.pk, 555, {"ok": True, "result": {"message_id": 10}}, "card")
        telegram.record_courier_message(order.pk, 555, {"ok": True, "result": {"message_id": 11}}, "loc")
        order.refresh_from_db()
        self.assertEqual(len(order.courier_messages), 2)
        with mock.patch.object(telegram, "call") as call:
            telegram._cleanup_entries(order.pk, list(order.courier_messages), "delivered")
        methods = {c.args[0]: c.args[1] for c in call.call_args_list}
        self.assertEqual(methods["deleteMessage"], {"chat_id": 555, "message_id": 11})
        edited = methods["editMessageText"]["text"]
        self.assertIn(f"#{order.pk} yetkazildi", edited)
        self.assertNotIn(order.phone, edited)
        order.refresh_from_db()
        self.assertEqual(order.courier_messages, [])


class ShiftSummaryTests(BotTestBase):
    def test_offline_shows_shift_summary(self):
        self.courier.is_online = True
        self.courier.online_changed_at = timezone.now() - timedelta(hours=2)
        self.courier.save()
        CourierShift.objects.create(courier=self.courier, branch=self.branch, started_at=timezone.now() - timedelta(hours=2))
        self.message(COURIER_TG, "🔴 Ishni tugatish (Offline)")
        text = self.last_text(COURIER_TG)
        self.assertIn("Smena yakuni", text)
        self.assertIn("2 soat", text)


class RussianCourierBotTests(BotTestBase):
    def setUp(self):
        super().setUp()
        from bot.middlewares.courier_lang import TranslateRequests

        courier_i18n._CACHE.clear()
        self.bot.session.middleware(TranslateRequests())

    def test_switch_to_russian_menu_and_buttons_work(self):
        self.press(COURIER_TG, "clang:ru")
        self.courier.refresh_from_db()
        self.assertEqual(self.courier.language, "ru")
        self.assertIn("Язык изменён", self.last_text(COURIER_TG))
        kb = self.keyboard_texts(self.session.sent(COURIER_TG)[-1].reply_markup)
        self.assertIn("🟢 Начать работу (Online)", kb)
        # Ruscha tugma bosildi — o'zbekcha handler ishlaydi, javob ruscha
        self.message(COURIER_TG, "💰 Отчёт за сегодня")
        self.assertIn("Отчёт за сегодня", self.last_text(COURIER_TG))

    def test_card_sent_from_the_site_is_translated(self):
        self.courier.language = "ru"
        self.courier.save()
        payload = courier_i18n.translate_payload(
            {"chat_id": COURIER_TG, "text": "🛵 <b>Sizga buyurtma #7 biriktirildi</b>\n💰 <b>45 000 so'm</b> · naqd — pulni oling",
             "reply_markup": {"inline_keyboard": [[{"text": "✅ Qabul qilaman", "callback_data": "cour:7:accept"}]]}},
            courier_i18n.courier_lang(COURIER_TG),
        )
        self.assertIn("Вам назначен заказ #7", payload["text"])
        self.assertIn("45 000 сум", payload["text"])
        self.assertEqual(payload["reply_markup"]["inline_keyboard"][0][0], {"text": "✅ Принимаю", "callback_data": "cour:7:accept"})

    def test_uzbek_courier_is_untouched(self):
        self.assertEqual(courier_i18n.translate("📦 Oldim", courier_i18n.courier_lang(COURIER_TG)), "📦 Oldim")


class StaffCancelTests(FlowBase):
    """Kuryer va menejer buyurtmani bekor qila oladi — faqat sababi bilan."""

    def post(self, name, body):
        return self.client.post(reverse(name), body, content_type="application/json")

    def test_courier_cancels_own_order_with_reason(self):
        order = self.order()
        self.client.force_login(order.courier)
        res = self.post("dashboard:courier_action", {"action": "cancel", "order": order.pk, "reason": " "})
        self.assertEqual(res.status_code, 409)  # sababsiz — yo'q
        res = self.post("dashboard:courier_action", {"action": "cancel", "order": order.pk, "reason": "Mijoz telefonni olmayapti"})
        self.assertEqual(res.status_code, 200)
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.CANCELLED)
        self.assertIn("Mijoz telefonni olmayapti", order.status_history.order_by("-pk").first().note)
        self.assertIn("Mijoz telefonni olmayapti", self.staff.call_args[0][1])

    def test_courier_cannot_cancel_other_couriers_order(self):
        order = self.order()
        other = self.b if order.courier == self.a else self.a
        self.client.force_login(other)
        res = self.post("dashboard:courier_action", {"action": "cancel", "order": order.pk, "reason": "Boshqa sabab"})
        self.assertEqual(res.status_code, 404)

    def test_manager_cancels_with_reason(self):
        order = self.order()
        manager = User.objects.create_user("mgr", password="x", role=User.Role.MANAGER, branch=self.branch)
        self.client.force_login(manager)
        res = self.post("dashboard:manager_action", {"action": "cancel", "order": order.pk, "reason": "Masalliq tugadi"})
        self.assertEqual(res.status_code, 200)
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.CANCELLED)
        res = self.post("dashboard:manager_action", {"action": "cancel", "order": order.pk, "reason": "Yana bir bor"})
        self.assertEqual(res.status_code, 409)  # yopilgan buyurtma

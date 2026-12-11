"""
Kuryer smenalari: "Ishni boshlash" → smena ochiladi; "Ishni tugatish" → yopiladi, natija (vaqt, yetkazilganlar, pul)
kuryer tarixiga yoziladi; menejer "Kuryerlar" bo'limida faqat o'z filiali kuryerlarini va ularning tarixini ko'radi.
"""
import json
from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.urls import reverse
from django.utils import timezone

from apps.branches.models import Branch, CourierShift
from apps.notifications import telegram

from .models import Order
from .services import place_order
from .tests import WED_13, CheckoutBase, User


def post(client, url, body):
    return client.post(url, json.dumps(body), content_type="application/json")


class CourierShiftTests(CheckoutBase):
    def setUp(self):
        super().setUp()
        for name in ("notify_status_change", "notify_courier_assigned", "notify_new_order"):
            p = mock.patch.object(telegram, name)
            p.start()
            self.addCleanup(p.stop)
        self.courier = User.objects.create_user(
            "kur", password="x", role=User.Role.COURIER, branch=self.branch, phone="+998901112299", first_name="Sardor",
        )
        self.manager = User.objects.create_user("mgr", password="x", role=User.Role.MANAGER, branch=self.branch)
        self.other_branch = Branch.objects.create(name="Chilonzor", address="x", latitude=41.28, longitude=69.2)

    def start_work(self):
        self.client.force_login(self.courier)
        self.gps(self.courier)
        res = post(self.client, reverse("dashboard:courier_action"), {"action": "online"})
        self.assertTrue(res.json()["online"])

    def finish_work(self):
        self.client.force_login(self.courier)
        res = post(self.client, reverse("dashboard:courier_action"), {"action": "offline"})
        self.assertFalse(res.json()["online"])

    def deliver(self, **extra):
        order = place_order(self.data(**extra), self.customer, now=WED_13)
        Order.objects.filter(pk=order.pk).update(courier=self.courier)
        order.refresh_from_db()
        for status in (Order.Status.ACCEPTED, Order.Status.COOKING, Order.Status.READY, Order.Status.ON_THE_WAY, Order.Status.DELIVERED):
            order.set_status(status)
        return order

    def test_shift_records_time_orders_and_money(self):
        before = self.deliver()  # smenadan oldin yetkazilgan — hisobga kirmaydi
        self.start_work()
        shift = CourierShift.objects.get(courier_id=self.courier.pk)
        self.assertTrue(shift.is_open)
        self.assertEqual(shift.branch_id, self.branch.pk)

        cash = self.deliver()
        card = self.deliver(payment="card")
        Order.objects.filter(pk=card.pk).update(courier_tip=Decimal("5000"))
        # Ikkinchi "Online" — yangi smena ochilmaydi
        post(self.client, reverse("dashboard:courier_action"), {"action": "online"})
        self.assertEqual(CourierShift.objects.filter(courier_id=self.courier.pk).count(), 1)

        self.finish_work()
        shift.refresh_from_db()
        self.assertFalse(shift.is_open)
        self.assertEqual(shift.end_reason, CourierShift.EndReason.SELF)
        self.assertEqual(shift.delivered_count, 2)
        self.assertEqual(shift.revenue, cash.total + card.total)
        self.assertEqual((shift.cash, shift.card), (cash.total, card.total))
        self.assertEqual(shift.earned, cash.delivery_price + card.delivery_price + Decimal("5000"))

        # Keyinroq naqd qabul qilinsa (updated_at o'zgaradi) — saqlangan tarix o'zgarmaydi
        Order.objects.filter(pk=cash.pk).update(cash_handed_over=True, updated_at=timezone.now() + timedelta(hours=1))
        shift.refresh_from_db()
        self.assertEqual(shift.delivered_count, 2)

    def test_manager_payload_and_blocking_closes_shift(self):
        from apps.dashboard.staff_views import manager_payload

        self.start_work()
        row = manager_payload(self.branch, self.manager)["couriers"][0]
        self.assertTrue(row["online"])
        self.assertIsNotNone(row["shiftStart"])

        # Menejer kuryerni bloklaydi — smena "menejer to'xtatdi" bilan yopiladi
        self.client.force_login(self.manager)
        self.client.post(reverse("dashboard:staff"), {"action": "toggle", "id": self.courier.pk})
        self.courier.refresh_from_db()
        self.assertFalse(self.courier.is_online)
        shift = CourierShift.objects.get(courier_id=self.courier.pk)
        self.assertEqual(shift.end_reason, CourierShift.EndReason.MANAGER)
        row = manager_payload(self.branch, self.manager)["couriers"]
        self.assertFalse(any(r["online"] for r in row))  # xaritada ko'rinmaydi (faqat online chiziladi)

    def test_courier_online_before_shift_history_gets_recovered_shift(self):
        started = timezone.now() - timedelta(hours=3)
        User.objects.filter(pk=self.courier.pk).update(is_online=True, online_changed_at=started)
        self.finish_work()
        shift = CourierShift.objects.get(courier_id=self.courier.pk)
        self.assertEqual(shift.started_at, started)
        self.assertGreaterEqual(shift.duration(), timedelta(hours=3))

    def test_couriers_section_lists_only_own_branch_couriers(self):
        stranger = User.objects.create_user("kur2", password="x", role=User.Role.COURIER, branch=self.other_branch, first_name="Begona")
        User.objects.create_user("cook", password="x", role=User.Role.COOK, branch=self.branch, first_name="Oshpaz")
        self.start_work()
        self.deliver()
        self.finish_work()

        self.client.force_login(self.manager)
        page = self.client.get(reverse("dashboard:couriers")).content.decode()
        self.assertIn("Sardor", page)
        self.assertNotIn("Begona", page)  # boshqa filial
        self.assertNotIn("Oshpaz", page)  # boshqa xodimlar aralashmaydi
        self.assertEqual(self.client.get(reverse("dashboard:courier_detail", args=[stranger.pk])).status_code, 404)

        detail = self.client.get(reverse("dashboard:courier_detail", args=[self.courier.pk]))
        self.assertEqual(detail.status_code, 200)
        day = detail.context["days"][0]
        self.assertEqual((day["delivered"], len(day["shifts"])), (1, 1))

        # Yangi ishga olingan kuryer darhol ro'yxatda
        User.objects.create_user("kur3", password="x", role=User.Role.COURIER, branch=self.branch, first_name="Yangi")
        self.assertIn("Yangi", self.client.get(reverse("dashboard:couriers")).content.decode())

        # Kuryer o'zi bu bo'limga kira olmaydi
        self.client.force_login(self.courier)
        self.assertNotEqual(self.client.get(reverse("dashboard:couriers")).status_code, 200)

    def test_super_admin_sees_all_branches(self):
        User.objects.create_user("kur2", password="x", role=User.Role.COURIER, branch=self.other_branch, first_name="Begona")
        admin = User.objects.create_user("sa", password="x", role=User.Role.SUPER_ADMIN)
        self.client.force_login(admin)
        page = self.client.get(reverse("dashboard:couriers")).content.decode()
        self.assertIn("Sardor", page)
        self.assertIn("Begona", page)

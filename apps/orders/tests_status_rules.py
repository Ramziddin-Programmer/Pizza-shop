"""
Buyurtma holatlari: state machine (orqaga qaytmaydi), doskada faqat keyingi qadam, bekor qilish — sabab bilan,
osilib qolgan buyurtmalar (qizil + menejerga ogohlantirish), xodimlar sahifasida superadmin loginlari ko'rinmaydi.
"""
from datetime import timedelta
from unittest import mock

from django.core.management import call_command
from django.urls import reverse
from django.utils import timezone

from apps.notifications import telegram

from .models import Order
from .services import place_order
from .tests import WED_13, CheckoutBase, User


class StatusRulesTests(CheckoutBase):
    def setUp(self):
        super().setUp()
        self.manager = User.objects.create_user("mgr", password="x", role=User.Role.MANAGER, branch=self.branch)
        self.order = place_order(self.data(orderType="pickup", location=None), self.customer, now=WED_13)

    def test_status_never_moves_backwards(self):
        o = self.order
        self.assertTrue(o.set_status(Order.Status.COOKING))
        self.assertTrue(o.set_status(Order.Status.READY))
        self.assertFalse(o.set_status(Order.Status.ACCEPTED))
        self.assertFalse(o.set_status(Order.Status.COOKING))
        self.assertFalse(o.set_status(Order.Status.ON_THE_WAY))  # olib ketishda "Yo'lda" yo'q
        o.refresh_from_db()
        self.assertEqual(o.status, Order.Status.READY)
        self.assertTrue(o.set_status(Order.Status.DELIVERED))
        self.assertFalse(o.set_status(Order.Status.CANCELLED))  # yopilgan qayta ochilmaydi

    def test_board_shows_only_next_step_and_rejects_backwards(self):
        self.order.set_status(Order.Status.READY)
        self.client.force_login(self.manager)
        res = self.client.get(reverse("dashboard:orders"))
        o = next(x for x in res.context["orders"] if x.pk == self.order.pk)
        self.assertEqual([s for s, _l in o.board_actions], [Order.Status.DELIVERED])
        self.client.post(reverse("dashboard:orders"), {"order": o.pk, "action": "status", "status": "accepted"})
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, Order.Status.READY)

    def test_overdue_and_stale_alert(self):
        Order.objects.filter(pk=self.order.pk).update(created_at=timezone.now() - timedelta(hours=5))
        self.order.refresh_from_db()
        self.assertTrue(self.order.is_overdue)
        with mock.patch.object(telegram, "notify_branch_staff") as notify:
            call_command("alert_stale_orders", stdout=mock.MagicMock())
            call_command("alert_stale_orders", stdout=mock.MagicMock())  # ikkinchi marta — qayta yuborilmaydi
        notify.assert_called_once()
        self.assertIn(f"#{self.order.pk}", notify.call_args.args[1])
        self.order.refresh_from_db()
        self.assertIsNotNone(self.order.stale_alerted_at)
        self.assertEqual(self.order.status, Order.Status.ACCEPTED)  # avtomatik yopilmaydi

    def test_staff_page_hides_superadmin_logins(self):
        User.objects.create_user("bigboss", password="x", role=User.Role.SUPER_ADMIN)
        admin = User.objects.create_user("boss2", password="x", role=User.Role.SUPER_ADMIN)
        self.client.force_login(admin)
        res = self.client.get(reverse("dashboard:staff"))
        self.assertEqual(res.status_code, 200)
        self.assertNotContains(res, "bigboss")
        self.assertNotContains(res, "create_superadmin")

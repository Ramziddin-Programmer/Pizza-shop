"""
Debugger tekshiruvida topilgan xatolar uchun regressiya testlari:
  1) yopilgan buyurtmani qayta ochib bonus "yaratish";
  4) noto'g'ri JSON shakli → 500;
  5) promokod limiti parallel buyurtmada oshib ketishi, bekor qilinganda limit qaytishi;
  6-7) xodimlar paneli: "NaN" choychaqa va son bo'lmagan ID → 500;
  9) to'lanmagan buyurtmalarni bekor qilish buyrug'i.

    python manage.py test apps.orders.tests_fixes
"""
import json
from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.core.management import call_command
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import BonusTransaction
from apps.orders import services
from apps.orders.models import Order, PromoCode
from apps.orders.services import CheckoutError, _scheduled_at, build_quote, place_order

from .tests import WED_13, CheckoutBase, User


class ClosedOrderTests(CheckoutBase):
    def make_order(self, **kw):
        BonusTransaction.apply(self.customer, Decimal("50000"), BonusTransaction.Type.MANUAL)
        order = Order.objects.create(
            user=self.customer, customer_name="Aziz", phone="+998901112233", delivery_type="pickup",
            subtotal=Decimal("100000"), total=Decimal("50000"), bonus_used=Decimal("50000"), **kw,
        )
        BonusTransaction.apply(self.customer, Decimal("-50000"), BonusTransaction.Type.SPEND, order=order)
        return order

    def test_closed_order_cannot_be_reopened(self):
        order = self.make_order()
        self.assertTrue(order.set_status(Order.Status.DELIVERED))
        self.assertFalse(order.set_status(Order.Status.CANCELLED))
        self.assertFalse(order.set_status(Order.Status.ACCEPTED))
        order.refresh_from_db()
        self.customer.refresh_from_db()
        self.assertEqual(order.status, Order.Status.DELIVERED)
        # Faqat keshbek (5% × 50 000) — bonus qaytarilmadi
        self.assertEqual(self.customer.bonus_balance, Decimal("2500"))

    def test_stale_object_does_not_apply_effects_twice(self):
        order = self.make_order()
        stale = Order.objects.get(pk=order.pk)  # boshqa xodimning eski nusxasi
        order.set_status(Order.Status.DELIVERED)
        self.assertFalse(stale.set_status(Order.Status.CANCELLED))
        self.customer.refresh_from_db()
        self.assertEqual(self.customer.bonus_balance, Decimal("2500"))
        self.assertFalse(BonusTransaction.objects.filter(order=order, type=BonusTransaction.Type.REFUND).exists())

    def test_admin_form_refuses_status_change_of_closed_order(self):
        from apps.orders.admin import OrderAdminForm

        order = self.make_order()
        order.set_status(Order.Status.CANCELLED)
        form = OrderAdminForm(instance=order)
        form.cleaned_data, form.changed_data = {"status": Order.Status.ACCEPTED}, ["status"]
        with self.assertRaises(Exception):
            form.clean_status()


class MalformedInputTests(CheckoutBase):
    def test_non_dict_location_and_table_do_not_crash(self):
        q = build_quote(self.data(location="abc"), at=WED_13)
        self.assertIn("location", q.errors)
        with self.assertRaises(CheckoutError):
            place_order(self.data(orderType="table", location=None, table="x"), now=WED_13)
        with self.assertRaises(CheckoutError):
            place_order(self.data(orderType="table", location=None, table={"number": 1, "time": 1930}), now=WED_13)
        self.assertIsNone(_scheduled_at(1930, WED_13))

    def test_quote_api_returns_200_not_500(self):
        res = self.client.post(reverse("orders:quote"), json.dumps(self.data(location=["x"])), content_type="application/json")
        self.assertEqual(res.status_code, 200)


class PromoLimitTests(CheckoutBase):
    def setUp(self):
        super().setUp()
        self.promo = PromoCode.objects.create(code="ONE", value=10, usage_limit=1, per_user_limit=5)

    def test_limit_rechecked_under_lock(self):
        real = services.build_quote

        def racing_quote(*args, **kwargs):
            q = real(*args, **kwargs)
            # Quote hisoblangandan keyin boshqa mijoz oxirgi promokodni ishlatib ulgurdi
            PromoCode.objects.filter(pk=self.promo.pk).update(used_count=1)
            return q

        with mock.patch.object(services, "build_quote", racing_quote):
            with self.assertRaises(CheckoutError) as ctx:
                place_order(self.data(promoCode="one"), self.customer, now=WED_13)
        self.assertIn("promoCode", ctx.exception.errors)
        self.assertFalse(Order.objects.exists())

    def test_cancel_frees_promo_usage(self):
        order = place_order(self.data(promoCode="one"), self.customer, now=WED_13)
        self.promo.refresh_from_db()
        self.assertEqual(self.promo.used_count, 1)
        order.set_status(Order.Status.CANCELLED)
        self.promo.refresh_from_db()
        self.assertEqual(self.promo.used_count, 0)


class StaffInputTests(CheckoutBase):
    def setUp(self):
        super().setUp()
        self.courier = User.objects.create_user("kuryer", password="x", role=User.Role.COURIER, branch=self.branch)
        self.manager = User.objects.create_user("menejer", password="x", role=User.Role.MANAGER, branch=self.branch)
        self.order = Order.objects.create(
            customer_name="Ali", phone="+998901112233", courier=self.courier, status=Order.Status.ON_THE_WAY, total=Decimal("1000"),
        )

    def post_json(self, name, body):
        return self.client.post(reverse(name), json.dumps(body), content_type="application/json")

    def test_courier_nan_tip_and_bad_id(self):
        self.client.force_login(self.courier)
        self.assertEqual(self.post_json("dashboard:courier_action", {"action": "delivered", "order": "abc"}).status_code, 404)
        res = self.post_json("dashboard:courier_action", {"action": "delivered", "order": self.order.pk, "tip": "NaN", "code": self.order.delivery_code})
        self.assertEqual(res.status_code, 200)
        self.order.refresh_from_db()
        self.assertEqual((self.order.status, self.order.courier_tip), (Order.Status.DELIVERED, Decimal("0")))

    def test_orders_board_bad_id_is_404(self):
        self.client.force_login(self.manager)
        res = self.client.post(reverse("dashboard:orders"), {"order": "abc", "action": "status", "status": "cooking"})
        self.assertEqual(res.status_code, 404)


class CancelUnpaidCommandTests(CheckoutBase):
    def test_old_unpaid_orders_cancelled_and_bonus_refunded(self):
        BonusTransaction.apply(self.customer, Decimal("5000"), BonusTransaction.Type.MANUAL)
        old = Order.objects.create(user=self.customer, customer_name="A", phone="+998901112233",
                                   status=Order.Status.PENDING_PAYMENT, payment_method="payme", bonus_used=Decimal("5000"))
        BonusTransaction.apply(self.customer, Decimal("-5000"), BonusTransaction.Type.SPEND, order=old)
        Order.objects.filter(pk=old.pk).update(created_at=timezone.now() - timedelta(hours=1))
        fresh = Order.objects.create(customer_name="B", phone="+998901112233", status=Order.Status.PENDING_PAYMENT, payment_method="payme")
        call_command("cancel_unpaid_orders", "--minutes", "30", stdout=mock.MagicMock())
        old.refresh_from_db()
        fresh.refresh_from_db()
        self.customer.refresh_from_db()
        self.assertEqual(old.status, Order.Status.CANCELLED)
        self.assertEqual(fresh.status, Order.Status.PENDING_PAYMENT)
        self.assertEqual(self.customer.bonus_balance, Decimal("5000"))

    def test_payment_claimed_orders_are_not_auto_cancelled(self):
        # Mijoz "To'ladim" bosgan: pulni menejer tekshiradi, 30 daqiqadan keyin ham avtomatik bekor qilinmaydi
        claimed = Order.objects.create(customer_name="A", phone="+998901112233", status=Order.Status.PENDING_PAYMENT,
                                       payment_method="payme", payment_claimed_at=timezone.now())
        Order.objects.filter(pk=claimed.pk).update(created_at=timezone.now() - timedelta(hours=1))
        call_command("cancel_unpaid_orders", "--minutes", "30", stdout=mock.MagicMock())
        claimed.refresh_from_db()
        self.assertEqual(claimed.status, Order.Status.PENDING_PAYMENT)


class ActiveOrderBarTests(CheckoutBase):
    """Mijoz kuzatish sahifasidan chiqib ketsa ham, har sahifa pastida ochiq buyurtmasi va kuryer kodi ko'rinadi."""

    def make_order(self, **extra):
        return Order.objects.create(user=self.customer, customer_name="A", phone="+998901112233", **extra)

    def test_open_order_shown_on_home_with_track_link(self):
        order = self.make_order(delivery_type=Order.DeliveryType.DELIVERY)
        self.client.force_login(self.customer)
        res = self.client.get(reverse("core:home"))
        bar = res.context["active_order_bar"]
        self.assertEqual([o["id"] for o in bar], [order.pk])
        self.assertIn(str(order.public_id), bar[0]["url"])
        self.assertEqual(bar[0]["code"], order.delivery_code)
        self.assertContains(res, bar[0]["url"].replace("&", "&amp;"))

    def test_closed_orders_and_other_customers_hidden(self):
        self.make_order(status=Order.Status.DELIVERED)
        Order.objects.create(customer_name="B", phone="+998901112244")
        self.client.force_login(self.customer)
        self.assertNotIn("active_order_bar", self.client.get(reverse("core:home")).context)

    def test_guest_session_orders_shown(self):
        order = Order.objects.create(customer_name="B", phone="+998901112244")
        session = self.client.session
        session["my_orders"] = [str(order.public_id)]
        session.save()
        bar = self.client.get(reverse("core:home")).context["active_order_bar"]
        self.assertEqual([o["id"] for o in bar], [order.pk])

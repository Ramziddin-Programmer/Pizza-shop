"""
Tahlil natijasidagi tuzatishlar testlari: oldindan buyurtmaga kuryer, kuryer biriktirish poygasi, stol bandligi,
yopiq filial → ochiq filial tavsiyasi, 24/7 ish vaqti, shaxsiy sahifalar keshi, savatcha sinxronlash,
CSP, menejer faqat o'z filiali aksiyalari, WebSocket guruhlari.
"""
import re
from datetime import datetime, time, timedelta
from decimal import Decimal

from asgiref.sync import async_to_sync
from django.db import connection
from django.test import override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from apps.branches.models import Branch
from apps.branches.services import assign_courier, auto_assign
from apps.core.models import SiteSettings
from apps.dashboard.consumers import _groups_for_user

from .models import HappyHour, Order
from .services import CheckoutError, build_quote, place_order, save_cart_snapshot
from .tests import TZ, WED_13, CheckoutBase, User


class PreorderCourierTests(CheckoutBase):
    def setUp(self):
        super().setUp()
        self.courier = User.objects.create_user("kur", password="x", role=User.Role.COURIER, branch=self.branch, is_online=True)
        self.gps(self.courier)

    def test_far_preorder_gets_courier_only_near_its_time(self):
        now = timezone.now()
        when = timezone.localtime(now + timedelta(days=1, hours=2)).replace(second=0, microsecond=0)
        order = place_order(self.data(scheduledAt=when.strftime("%Y-%m-%dT%H:%M")), self.customer, now=now)
        order.refresh_from_db()
        self.assertIsNone(order.courier)  # 2 kun oldin kuryer band qilinmaydi
        # Kuryer boshqa (hozirgi) buyurtmani olishi mumkin
        now_order = place_order(self.data(), self.customer, now=WED_13)
        now_order.refresh_from_db()
        self.assertEqual(now_order.courier, self.courier)

    def test_preorder_is_assigned_when_time_is_near(self):
        soon = timezone.now() + timedelta(minutes=40)
        order = place_order(self.data(), self.customer, now=WED_13)
        Order.objects.filter(pk=order.pk).update(courier=None, scheduled_at=soon)
        order.refresh_from_db()
        self.assertEqual(auto_assign(order), self.courier)


class AssignRaceTests(CheckoutBase):
    def test_auto_assign_does_not_override_manager_choice(self):
        a = User.objects.create_user("a", password="x", role=User.Role.COURIER, branch=self.branch, is_online=True)
        b = User.objects.create_user("b", password="x", role=User.Role.COURIER, branch=self.branch, is_online=True)
        order = place_order(self.data(), self.customer, now=WED_13)  # GPS yo'q — avtomatik biriktirilmadi
        stale = Order.objects.get(pk=order.pk)  # avtomatik taqsimlash qo'lidagi eski nusxa
        self.assertIsNone(assign_courier(order, a, None))  # menejer tanladi
        self.assertIsNotNone(assign_courier(stale, b, None, auto=True))
        order.refresh_from_db()
        self.assertEqual(order.courier, a)

    @override_settings(COURIER_BATCH_MAX=1)  # bir yo'nalishga qo'shish o'chiq — kuryer band
    def test_auto_assign_skips_courier_that_became_busy(self):
        c = User.objects.create_user("c", password="x", role=User.Role.COURIER, branch=self.branch, is_online=True)
        first = place_order(self.data(), self.customer, now=WED_13)
        second = place_order(self.data(), self.customer, now=WED_13)
        assign_courier(first, c, None)
        self.assertIsNotNone(assign_courier(second, c, None, auto=True))
        second.refresh_from_db()
        self.assertIsNone(second.courier)


class TableBookingTests(CheckoutBase):
    def table(self, number=3, t="19:30"):
        return self.data(orderType="table", location=None, table={"number": number, "guests": 2, "time": t})

    def test_same_table_same_time_is_refused(self):
        self.site.table_count = 10
        self.site.save()
        place_order(self.table(), self.customer, now=WED_13)
        other = User.objects.create_user("vali", password="x", phone="+998901234567")
        with self.assertRaises(CheckoutError) as e:
            place_order(self.table(t="20:30"), other, now=WED_13)  # 1 soat keyin — hali band
        self.assertIn("already booked by another guest", e.exception.errors["table"])
        place_order(self.table(number=4, t="20:30"), other, now=WED_13)  # boshqa stol — mumkin
        place_order(self.table(t="22:00"), other, now=WED_13)  # 2.5 soatdan keyin — bo'sh

    def test_cancelled_booking_frees_the_table(self):
        self.site.table_count = 10
        self.site.save()
        order = place_order(self.table(), self.customer, now=WED_13)
        order.set_status(Order.Status.CANCELLED)
        place_order(self.table(), self.customer, now=WED_13)


class ClosedBranchTests(CheckoutBase):
    def setUp(self):
        super().setUp()
        # Markaziy filial 18:00 gacha, ikkinchisi 24/7
        self.branch.opening_time, self.branch.closing_time = time(9), time(12)
        self.branch.save()
        self.open_branch = Branch.objects.create(
            name="Chilonzor", address="Bunyodkor 1", latitude=Decimal("41.28"), longitude=Decimal("69.21"),
            opening_time=time(0), closing_time=time(0),
        )

    def test_pickup_at_closed_branch_suggests_open_one(self):
        q = build_quote(self.data(orderType="pickup", location=None, branchId=self.branch.pk), self.customer, at=WED_13)
        self.assertIn("closed", q.errors["branch"])
        self.assertIn("Chilonzor", q.errors["branch"])
        self.assertEqual(q.as_json()["suggestedBranch"]["id"], self.open_branch.pk)
        with self.assertRaises(CheckoutError):
            place_order(self.data(orderType="pickup", location=None, branchId=self.branch.pk), self.customer, now=WED_13)
        order = place_order(self.data(orderType="pickup", location=None, branchId=self.open_branch.pk), self.customer, now=WED_13)
        self.assertEqual(order.branch, self.open_branch)

    def test_delivery_goes_to_nearest_open_branch_and_tells_customer(self):
        q = build_quote(self.data(), self.customer, at=WED_13)
        self.assertEqual(q.branch, self.open_branch)
        self.assertIn("Markaziy", q.branch_notice)
        self.assertNotIn("form", q.errors)

    def test_invalid_branch_is_an_error_not_a_silent_fallback(self):
        q = build_quote(self.data(orderType="pickup", location=None, branchId=999999), self.customer, at=WED_13)
        self.assertIn("branch", q.errors)


class WorkingHoursTests(CheckoutBase):
    def test_equal_opening_and_closing_means_24_7(self):
        site = SiteSettings.load()
        site.opening_time = site.closing_time = time(0, 0)
        site.save()
        night = timezone.make_aware(datetime(2026, 12, 2, 3, 0), TZ)
        self.assertTrue(site.is_open(night))
        self.assertTrue(site.is_open(WED_13))
        self.assertEqual(site.working_hours_display, "24/7")


class PrivacyAndSecurityHeadersTests(CheckoutBase):
    def test_logged_in_pages_are_not_cached_and_have_csp_nonce(self):
        anon = self.client.get(reverse("core:home"))
        self.assertNotIn("no-store", anon.get("Cache-Control", ""))
        csp = anon["Content-Security-Policy"]
        nonce = re.search(r"'nonce-([^']+)'", csp).group(1)
        self.assertIn(f'nonce="{nonce}"', anon.content.decode())
        self.assertIn("object-src 'none'", csp)
        self.assertNotIn("'unsafe-inline'", csp.split("script-src")[1].split(";")[0])
        self.client.force_login(self.customer)
        page = self.client.get(reverse("core:home"))
        self.assertIn("no-store", page["Cache-Control"])
        # Har bir inline skript nonce bilan, inline on*= handler yo'q
        html = page.content.decode()
        for tag in re.findall(r"<script(?![^>]*\bsrc=)(?![^>]*application/(?:ld\+)?json)[^>]*>", html):
            self.assertIn("nonce=", tag)
        self.assertIsNone(re.search(r"\son(click|submit|change|load|error)=\"", html))


class CartSyncTests(CheckoutBase):
    def test_sync_uses_constant_queries(self):
        lines = [{"productId": self.product.pk, "sizeId": self.size.pk, "qty": 1}] * 20 + [{"productId": 99999, "sizeId": 1, "qty": 1}]
        with CaptureQueriesContext(connection) as ctx:
            save_cart_snapshot(self.customer, lines)
        self.assertLess(len(ctx.captured_queries), 20)
        self.assertEqual(len(self.customer.saved_cart.lines), 20)  # yaroqsiz qator tushib qoldi


class BranchScopedPromotionsTests(CheckoutBase):
    def setUp(self):
        super().setUp()
        self.other = Branch.objects.create(name="Chilonzor", address="B", latitude=Decimal("41.28"), longitude=Decimal("69.21"))
        self.manager = User.objects.create_user("mgr", password="x", role=User.Role.MANAGER, branch=self.branch)

    def test_manager_creates_happy_hours_only_for_own_branch(self):
        self.client.force_login(self.manager)
        url = reverse("dashboard:promotions")
        self.client.post(url, {"action": "hh_create", "title": "Tush", "start_time": "12:00", "end_time": "15:00",
                               "discount_percent": 20, "branch": self.other.pk})
        hh = HappyHour.objects.get()
        self.assertEqual(hh.branch, self.branch)  # boshqa filial tanlab bo'lmaydi
        foreign = HappyHour.objects.create(title="B", start_time=time(12), end_time=time(15), discount_percent=30, branch=self.other)
        common = HappyHour.objects.create(title="All", start_time=time(12), end_time=time(15), discount_percent=5)
        page = self.client.get(url)
        self.assertNotContains(page, ">B <")
        self.client.post(url, {"action": "hh_delete", "id": foreign.pk})
        self.client.post(url, {"action": "hh_toggle", "id": common.pk})
        self.assertTrue(HappyHour.objects.filter(pk=foreign.pk).exists())
        common.refresh_from_db()
        self.assertTrue(common.is_active)

    def test_branch_happy_hour_applies_only_to_that_branch(self):
        HappyHour.objects.create(title="B", start_time=time(12), end_time=time(15), discount_percent=30, branch=self.other)
        q = build_quote(self.data(orderType="pickup", location=None, branchId=self.branch.pk), at=WED_13)
        self.assertNotEqual(q.auto_discount_kind, "happy_hour")
        q = build_quote(self.data(orderType="pickup", location=None, branchId=self.other.pk), at=WED_13)
        self.assertEqual(q.auto_discount_kind, "happy_hour")


class WebSocketGroupTests(CheckoutBase):
    def test_unassigned_staff_gets_no_events(self):
        cook = User.objects.create_user("cook", password="x", role=User.Role.COOK)
        admin = User.objects.create_user("sa", password="x", role=User.Role.SUPER_ADMIN)
        mgr = User.objects.create_user("m", password="x", role=User.Role.MANAGER, branch=self.branch)
        self.assertEqual(async_to_sync(_groups_for_user)(cook), [])
        self.assertEqual(async_to_sync(_groups_for_user)(admin), ["staff.all"])
        self.assertEqual(async_to_sync(_groups_for_user)(mgr), [f"staff.branch.{self.branch.pk}"])



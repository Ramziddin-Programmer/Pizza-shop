"""
1-bosqich testlari: bepul pitsa, tug'ilgan kun, zonalar, oldindan buyurtma, sevimlilar, sharhlar,
qayta buyurtma, jonli kuzatuv va Super Admin bo'limlari.
"""
import io
import json
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from apps.catalog.models import Favorite, ProductReview, ProductSize
from apps.notifications import telegram

from .loyalty import birthday_active, loyalty_status
from .models import DeliveryZone, Order, OrderItem, PromoBroadcast
from .services import CheckoutError, build_quote, place_order
from .tests import FAR, NEAR, TZ, WED_13, CheckoutBase, User

# NEAR (41.32, 69.25) ichida qoladigan to'rtburchak
ZONE_POLY = [[41.30, 69.22], [41.30, 69.28], [41.34, 69.28], [41.34, 69.22]]


def png_file(name="p.png"):
    buf = io.BytesIO()
    Image.new("RGB", (40, 30), "orange").save(buf, "PNG")
    return SimpleUploadedFile(name, buf.getvalue(), content_type="image/png")


class Stage1Base(CheckoutBase):
    def setUp(self):
        super().setUp()
        self.site.loyalty_every_orders = 5
        self.site.birthday_discount_percent = 15
        self.site.birthday_window_days = 3
        self.site.save()

    def delivered_orders(self, n, user=None):
        orders = []
        for _ in range(n):
            o = Order.objects.create(user=user or self.customer, customer_name="Aziz", phone="+998901112233",
                                     total=Decimal("80000"), status=Order.Status.DELIVERED)
            OrderItem.objects.create(order=o, product=self.product, product_name="Pepperoni", size_label="28 sm",
                                     base_price=Decimal("80000"), quantity=1)
            orders.append(o)
        return orders


class LoyaltyTests(Stage1Base):
    def test_every_fifth_delivered_order_unlocks_free_medium_pizza(self):
        self.delivered_orders(4)
        st = loyalty_status(self.customer, self.site)
        self.assertEqual((st["progress"], st["left"], st["available"]), (4, 1, 0))
        q = build_quote(self.data(freePizza={"productId": self.product.pk}), self.customer, at=WED_13)
        self.assertIn("freePizza", q.errors)

        self.delivered_orders(1)
        q = build_quote(self.data(freePizza={"productId": self.product.pk}), self.customer, at=WED_13)
        self.assertNotIn("freePizza", q.errors)
        self.assertEqual(q.subtotal, Decimal("160000"))  # sovg'a 0 so'm
        order = place_order(self.data(freePizza={"productId": self.product.pk}), self.customer, now=WED_13)
        gift = order.items.get(is_gift=True)
        self.assertEqual((gift.base_price, gift.size_label.startswith("28")), (Decimal("0"), True))
        # Bitta sovg'a ishlatildi — keyingisi yana 5 ta buyurtmadan keyin
        self.assertEqual(loyalty_status(self.customer, self.site)["available"], 0)

    def test_cancelled_gift_order_returns_the_gift(self):
        self.delivered_orders(5)
        order = place_order(self.data(freePizza={"productId": self.product.pk}), self.customer, now=WED_13)
        order.set_status(Order.Status.CANCELLED)
        self.assertEqual(loyalty_status(self.customer, self.site)["available"], 1)

    def test_guest_has_no_loyalty(self):
        self.assertIsNone(loyalty_status(None, self.site))


class BirthdayTests(Stage1Base):
    def test_window_and_year_boundary(self):
        self.customer.birth_date = date(1995, 12, 4)
        self.assertTrue(birthday_active(self.customer, self.site, date(2026, 12, 2)))
        self.assertTrue(birthday_active(self.customer, self.site, date(2026, 12, 7)))
        self.assertFalse(birthday_active(self.customer, self.site, date(2026, 12, 8)))
        self.customer.birth_date = date(1990, 12, 31)
        self.assertTrue(birthday_active(self.customer, self.site, date(2027, 1, 2)))
        self.customer.birth_date = date(1992, 2, 29)
        self.assertTrue(birthday_active(self.customer, self.site, date(2027, 2, 28)))

    def test_birthday_discount_in_quote(self):
        self.customer.birth_date = date(1995, 12, 3)
        self.customer.save()
        q = build_quote(self.data(), self.customer, at=WED_13)
        self.assertEqual(q.auto_discount_kind, "birthday")
        self.assertEqual(q.auto_discount, Decimal("24000"))  # 15% × 160 000
        self.assertEqual(build_quote(self.data(), None, at=WED_13).auto_discount, 0)

    def test_birth_date_set_only_once(self):
        self.client.force_login(self.customer)
        self.client.post(reverse("accounts:set_birthday"), {"birth_date": "1995-05-10"})
        self.client.post(reverse("accounts:set_birthday"), {"birth_date": "1995-12-03"})
        self.customer.refresh_from_db()
        self.assertEqual(self.customer.birth_date, date(1995, 5, 10))


class ZoneTests(Stage1Base):
    def test_zone_price_and_outside_zone(self):
        DeliveryZone.objects.create(name="Markaz", polygon=ZONE_POLY, price=Decimal("12000"), estimated_minutes=35)
        q = build_quote(self.data(), at=WED_13)
        self.assertEqual((q.zone.name, q.delivery_price, q.delivery_minutes), ("Markaz", Decimal("12000"), 35))
        self.assertIn("location", build_quote(self.data(location=FAR), at=WED_13).errors)

    def test_free_delivery_threshold(self):
        DeliveryZone.objects.create(name="Markaz", polygon=ZONE_POLY, price=Decimal("12000"), free_from=Decimal("150000"))
        self.assertEqual(build_quote(self.data(), at=WED_13).delivery_price, 0)  # 160 000 ≥ 150 000
        self.assertEqual(build_quote(self.data(items=self.items(qty=1)), at=WED_13).delivery_price, Decimal("12000"))

    def test_inactive_zones_fall_back_to_distance_tariffs(self):
        DeliveryZone.objects.create(name="Off", polygon=ZONE_POLY, price=Decimal("99000"), is_active=False)
        self.assertEqual(build_quote(self.data(), at=WED_13).delivery_price, Decimal("10000"))

    def test_contains(self):
        z = DeliveryZone(polygon=ZONE_POLY)
        self.assertTrue(z.contains(41.32, 69.25))
        self.assertFalse(z.contains(41.60, 69.80))


class PreorderTests(Stage1Base):
    def setUp(self):
        super().setUp()
        self.site.opening_time, self.site.closing_time = time(10, 0), time(23, 0)
        self.site.save()
        self.night = timezone.make_aware(datetime(2026, 12, 2, 2, 0), TZ)  # yopiq

    def test_closed_shop_requires_preorder_time(self):
        with self.assertRaises(CheckoutError) as e:
            place_order(self.data(), self.customer, now=self.night)
        self.assertIn("form", e.exception.errors)
        order = place_order(self.data(scheduledAt="2026-12-02T11:00"), self.customer, now=self.night)
        self.assertEqual(timezone.localtime(order.scheduled_at).hour, 11)

    def test_preorder_time_limits(self):
        for bad in ("2026-12-02T03:00", "2026-12-02T08:00", "2026-12-09T12:00", "nonsense"):
            with self.assertRaises(CheckoutError) as e:
                place_order(self.data(scheduledAt=bad), self.customer, now=self.night)
            self.assertIn("scheduledAt", e.exception.errors, bad)


class FavoritesAndReviewsTests(Stage1Base):
    def test_toggle_favorite(self):
        url = reverse("catalog:favorite_toggle")
        body = json.dumps({"productId": self.product.pk})
        self.assertEqual(self.client.post(url, body, content_type="application/json").status_code, 403)
        self.client.force_login(self.customer)
        self.assertTrue(self.client.post(url, body, content_type="application/json").json()["favorite"])
        self.assertTrue(Favorite.objects.filter(user=self.customer, product=self.product).exists())
        self.assertFalse(self.client.post(url, body, content_type="application/json").json()["favorite"])
        self.assertFalse(Favorite.objects.exists())

    @override_settings(MEDIA_ROOT="media_test")
    def test_photo_review_only_for_delivered_and_once(self):
        import shutil

        self.addCleanup(shutil.rmtree, "media_test", ignore_errors=True)
        delivered = self.delivered_orders(1)[0]
        pending = Order.objects.create(user=self.customer, customer_name="A", phone="+998901112233", total=1)
        self.client.force_login(self.customer)
        url = reverse("catalog:review_create")
        res = self.client.post(url, {"order": pending.public_id, "product": self.product.pk, "rating": 5})
        self.assertEqual(res.status_code, 400)
        res = self.client.post(url, {"order": delivered.public_id, "product": self.product.pk, "rating": 7})
        self.assertIn("rating", res.json()["errors"])
        res = self.client.post(url, {"order": delivered.public_id, "product": self.product.pk, "rating": 4, "text": "Zo'r!", "photo": png_file()})
        self.assertEqual(res.status_code, 201, res.content)
        review = ProductReview.objects.get()
        self.assertTrue(review.photo.name.endswith(".webp"))
        self.assertFalse(review.is_approved)
        res = self.client.post(url, {"order": delivered.public_id, "product": self.product.pk, "rating": 5})
        self.assertEqual(res.status_code, 400)

        # Tasdiqlangandan keyin kartochkada ko'rinadi
        self.assertNotContains(self.client.get(reverse("core:home")), "Zo&#x27;r!")
        review.is_approved = True
        review.save()
        home = self.client.get(reverse("core:home"))
        self.assertContains(home, '"reviewsCount": 1')
        self.assertContains(home, '"rating": 4.0')


class TrackingAndReorderTests(Stage1Base):
    def test_track_page_status_api_and_reorder(self):
        with self.captureOnCommitCallbacks(execute=True):
            order = place_order(self.data(), self.customer, now=WED_13)
        res = self.client.get(reverse("orders:track", args=[order.public_id]))
        self.assertContains(res, "orderTracker")
        data = self.client.get(reverse("orders:status", args=[order.public_id])).json()["order"]
        self.assertEqual((data["status"], data["step"], data["active"]), ("accepted", 1, True))
        order.set_status(Order.Status.COOKING)
        self.assertEqual(self.client.get(reverse("orders:status", args=[order.public_id])).json()["order"]["step"], 2)

        url = reverse("orders:reorder", args=[order.public_id])
        self.assertEqual(self.client.post(url).status_code, 403)
        other = User.objects.create_user("other", password="x")
        self.client.force_login(other)
        self.assertEqual(self.client.post(url).status_code, 404)
        self.client.force_login(self.customer)
        res = self.client.post(url).json()
        self.assertEqual((len(res["items"]), res["items"][0]["qty"], res["items"][0]["unitPrice"]), (1, 2, 80000))
        self.product.is_available = False
        self.product.save()
        self.assertEqual(self.client.post(url).status_code, 400)

    def test_profile_page(self):
        self.delivered_orders(5)
        Favorite.objects.create(user=self.customer, product=self.product)
        self.client.force_login(self.customer)
        res = self.client.get(reverse("accounts:profile"))
        self.assertContains(res, "Same as last time")
        self.assertContains(res, "favorites-data")
        self.assertEqual(res.context["loyalty"]["available"], 1)

    def test_telegram_progress_bar(self):
        order = Order.objects.create(customer_name="A", phone="+998901112233", total=1, status=Order.Status.COOKING)
        bar = telegram.progress_bar(order)
        self.assertIn("✅", bar)
        self.assertIn("<b>Tayyorlanmoqda</b>", bar)


class SuperAdminPagesTests(Stage1Base):
    def setUp(self):
        super().setUp()
        self.admin = User.objects.create_user("boss", password="x", role=User.Role.SUPER_ADMIN)
        self.manager = User.objects.create_user("mgr", password="x", role=User.Role.MANAGER, branch=self.branch)

    def test_pages_only_for_super_admin(self):
        names = ["admin_analytics", "admin_zones", "admin_customers", "admin_products", "admin_reviews", "branches", "audit"]
        self.client.force_login(self.manager)
        for n in names:
            self.assertNotEqual(self.client.get(reverse(f"dashboard:{n}")).status_code, 200, n)
        self.client.force_login(self.admin)
        self.delivered_orders(2)
        for n in names:
            self.assertEqual(self.client.get(reverse(f"dashboard:{n}")).status_code, 200, n)
        self.assertContains(self.client.get(reverse("dashboard:admin_analytics")), "chart-days")

    def test_zone_crud_and_free_delivery_setting(self):
        self.client.force_login(self.admin)
        url = reverse("dashboard:admin_zones")
        res = self.client.post(url, {"name": "Bad", "price": 1000, "estimated_minutes": 30, "color": "#ff0000", "polygon": "[]"})
        self.assertEqual(res.status_code, 200)
        self.assertFalse(DeliveryZone.objects.exists())
        self.client.post(url, {"name": "Markaz", "price": 12000, "estimated_minutes": 30, "color": "#ff0000",
                               "is_active": "on", "polygon": json.dumps(ZONE_POLY)})
        zone = DeliveryZone.objects.get()
        self.assertEqual(len(zone.polygon), 4)
        self.client.post(url, {"action": "settings", "free_delivery_from": "150000"})
        self.site.refresh_from_db()
        self.assertEqual(self.site.free_delivery_from, Decimal("150000"))
        self.client.post(url, {"action": "delete", "id": zone.pk})
        self.assertFalse(DeliveryZone.objects.exists())

    def test_staff_create_block_delete_and_protect_admins(self):
        self.client.force_login(self.admin)
        url = reverse("dashboard:staff")
        res = self.client.post(url, {"action": "create", "username": "oshpaz1", "first_name": "Bobur", "role": "cook", "branch": self.branch.pk})
        cook = User.objects.get(username="oshpaz1")
        self.assertEqual((cook.role, cook.branch_id, cook.must_change_password), (User.Role.COOK, self.branch.pk, True))
        # Vaqtinchalik parol faqat shu javobda ko'rsatiladi va keshlanmaydi
        temp = res.context["temp_password"]
        self.assertTrue(cook.check_password(temp))
        self.assertIn("no-store", res["Cache-Control"])
        self.assertNotContains(self.client.get(url), temp)
        self.client.post(url, {"action": "toggle", "id": cook.pk})
        cook.refresh_from_db()
        self.assertFalse(cook.is_active)
        # Super Admin'ni bu yerdan o'chirib bo'lmaydi
        self.assertEqual(self.client.post(url, {"action": "delete", "id": self.admin.pk}).status_code, 404)
        self.client.post(url, {"action": "delete", "id": cook.pk})
        self.assertFalse(User.objects.filter(username="oshpaz1").exists())

    def test_cook_role_home(self):
        cook = User.objects.create_user("cook", password="x", role=User.Role.COOK, branch=self.branch)
        self.client.force_login(cook)
        self.assertEqual(self.client.get(reverse("dashboard:cook_home")).status_code, 200)
        self.assertNotEqual(self.client.get(reverse("dashboard:orders")).status_code, 200)

    @override_settings(MEDIA_ROOT="media_test")
    def test_product_price_image_and_availability(self):
        import shutil

        self.addCleanup(shutil.rmtree, "media_test", ignore_errors=True)
        self.client.force_login(self.admin)
        self.client.post(reverse("dashboard:admin_products"), {
            "id": self.product.pk, f"size-{self.size.pk}": "85000", "is_active": "on", "image": png_file(),
        })
        self.size.refresh_from_db()
        self.product.refresh_from_db()
        self.assertEqual(self.size.price, Decimal("85000"))
        self.assertFalse(self.product.is_available)
        self.assertTrue(self.product.image.name.endswith(".webp"))

    def test_top100_and_broadcast(self):
        self.delivered_orders(3)
        top = telegram.top_customers(100)
        self.assertEqual((top[0], top[0].delivered_count), (self.customer, 3))
        self.client.force_login(self.admin)
        with mock.patch.object(telegram, "is_configured", return_value=True), \
                mock.patch.object(telegram, "run_in_background") as bg:
            # 1-qadam: faqat namuna va soni — hech narsa yuborilmaydi
            res = self.client.post(reverse("dashboard:admin_customers"), {"message": "Rahmat, {name}!"})
            self.assertFalse(PromoBroadcast.objects.exists())
            self.assertEqual(res.context["recipients_count"], 1)
            self.assertIn(f"Rahmat, {self.customer.display_name}!", res.context["preview_text"])
            # Tasdiqda soni mos kelmasa — yana namuna, yuborilmaydi
            self.client.post(reverse("dashboard:admin_customers"),
                             {"message": "Rahmat, {name}!", "action": "send", "confirmed": "yes", "expected": "5"})
            self.assertFalse(PromoBroadcast.objects.exists())
            # 2-qadam: tasdiqlandi
            self.client.post(reverse("dashboard:admin_customers"),
                             {"message": "Rahmat, {name}!", "action": "send", "confirmed": "yes", "expected": "1"})
        b = PromoBroadcast.objects.get()
        self.assertEqual((b.audience, b.recipients), ("top100", 1))
        bg.assert_called_once()

    def test_review_moderation(self):
        order = self.delivered_orders(1)[0]
        r = ProductReview.objects.create(user=self.customer, order=order, product=self.product, rating=5)
        self.client.force_login(self.admin)
        self.client.post(reverse("dashboard:admin_reviews"), {"id": r.pk, "action": "approve"})
        r.refresh_from_db()
        self.assertTrue(r.is_approved)

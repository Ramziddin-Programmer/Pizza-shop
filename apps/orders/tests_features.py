"""
Yangi imkoniyatlar: SMS kod (OTP), mijozning o'zi bekor qilishi, buyurtmani baholash, "Do'stingni taklif qil",
so'rovlar sonini cheklash (rate limit).

    python manage.py test apps.orders.tests_features
"""
import json
import re
from decimal import Decimal
from unittest import mock

from django.core.cache import cache
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import BonusTransaction
from apps.notifications import sms

from .models import Order, OrderRating
from .tests import CheckoutBase, User


def post(client, url, data=None):
    return client.post(url, json.dumps(data or {}), content_type="application/json")


class FeatureBase(CheckoutBase):
    def setUp(self):
        super().setUp()
        cache.clear()
        sms.outbox.clear()
        self.client.force_login(self.customer)  # buyurtma faqat hisobga kirgan mijozdan

    def place(self, client=None, **extra):
        res = post(client or self.client, reverse("orders:place"), self.data(**extra))
        self.assertEqual(res.status_code, 201, res.content)
        return Order.objects.get(pk=res.json()["order"]["id"])

    def last_code(self):
        return re.search(r"(\d{4})\s*$", sms.outbox[-1]["text"]).group(1)


@override_settings(PHONE_VERIFICATION_REQUIRED=True)
class OtpTests(FeatureBase):
    def test_order_needs_sms_code(self):
        res = post(self.client, reverse("orders:place"), self.data())
        self.assertEqual(res.status_code, 400)
        self.assertTrue(res.json()["needOtp"])
        self.assertFalse(Order.objects.exists())

        res = post(self.client, reverse("accounts:otp_send"), {"phone": "90 111 22 33"})
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(sms.outbox[-1]["phone"], "+998901112233")
        code = self.last_code()

        wrong = "0000" if code != "0000" else "1111"
        res = post(self.client, reverse("accounts:otp_verify"), {"phone": "+998901112233", "code": wrong})
        self.assertEqual(res.status_code, 400)
        res = post(self.client, reverse("accounts:otp_verify"), {"phone": "+998901112233", "code": code})
        self.assertEqual(res.status_code, 200, res.content)

        self.place()  # endi tasdiqlangan — buyurtma o'tadi

    def test_resend_cooldown_and_attempt_limit(self):
        post(self.client, reverse("accounts:otp_send"), {"phone": "+998901112233"})
        res = post(self.client, reverse("accounts:otp_send"), {"phone": "+998901112233"})
        self.assertEqual(res.status_code, 429)
        self.assertEqual(len(sms.outbox), 1)
        code = self.last_code()
        wrong = "0000" if code != "0000" else "1111"
        for _i in range(5):
            post(self.client, reverse("accounts:otp_verify"), {"phone": "+998901112233", "code": wrong})
        # 5 ta xatodan keyin to'g'ri kod ham qabul qilinmaydi — yangisini so'rash kerak
        res = post(self.client, reverse("accounts:otp_verify"), {"phone": "+998901112233", "code": code})
        self.assertEqual(res.status_code, 400)

    def test_telegram_verified_customer_skips_code(self):
        self.customer.phone_verified_at = timezone.now()
        self.customer.save()
        self.client.force_login(self.customer)
        self.place()

    def test_verifying_saves_phone_to_profile(self):
        user = User.objects.create_user("vali", password="x")
        self.client.force_login(user)
        post(self.client, reverse("accounts:otp_send"), {"phone": "+998935554433"})
        post(self.client, reverse("accounts:otp_verify"), {"phone": "+998935554433", "code": self.last_code()})
        user.refresh_from_db()
        self.assertEqual(user.phone, "+998935554433")
        self.assertIsNotNone(user.phone_verified_at)


class CancelTests(FeatureBase):
    def test_guest_cancels_own_order(self):
        order = self.place()
        other = self.client_class()
        res = post(other, reverse("orders:cancel", args=[order.public_id]))
        self.assertEqual(res.status_code, 403)  # havolani bilgan begona odam bekor qilolmaydi

        res = post(self.client, reverse("orders:cancel", args=[order.public_id]), {"reason": "Fikrim o'zgardi"})
        self.assertEqual(res.status_code, 200, res.content)
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.CANCELLED)
        self.assertIn("Fikrim", order.status_history.last().note)

    def test_cannot_cancel_after_kitchen_started(self):
        order = self.place()
        order.set_status(Order.Status.COOKING)
        res = post(self.client, reverse("orders:cancel", args=[order.public_id]))
        self.assertEqual(res.status_code, 400)
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.COOKING)

    def test_cancel_refunds_bonus(self):
        BonusTransaction.apply(self.customer, Decimal("10000"), BonusTransaction.Type.MANUAL)
        self.client.force_login(self.customer)
        order = self.place(useBonus=True)
        self.assertGreater(order.bonus_used, 0)
        post(self.client, reverse("orders:cancel", args=[order.public_id]))
        self.customer.refresh_from_db()
        self.assertEqual(self.customer.bonus_balance, Decimal("10000"))

    def test_tracker_shows_cancel_only_to_owner(self):
        order = self.place()
        self.assertTrue(self.client.get(reverse("orders:status", args=[order.public_id])).json()["order"]["canCancel"])
        other = self.client_class()
        self.assertFalse(other.get(reverse("orders:status", args=[order.public_id])).json()["order"]["canCancel"])


class RatingTests(FeatureBase):
    def test_rate_delivered_order_once(self):
        order = self.place()
        url = reverse("orders:rate", args=[order.public_id])
        self.assertEqual(post(self.client, url, {"rating": 5}).status_code, 400)  # hali yetkazilmagan
        order.set_status(Order.Status.DELIVERED)
        res = post(self.client, url, {"rating": 5, "tags": ["tasty", "bogus"], "comment": "Zo'r"})
        self.assertEqual(res.status_code, 201, res.content)
        rating = OrderRating.objects.get(order=order)
        self.assertEqual((rating.rating, rating.tags), (5, ["tasty"]))
        self.assertEqual(post(self.client, url, {"rating": 4}).status_code, 400)  # ikkinchi marta — yo'q

    def test_low_rating_alerts_staff(self):
        order = self.place()
        order.set_status(Order.Status.DELIVERED)
        with mock.patch("apps.notifications.telegram.notify_staff") as notify:
            post(self.client, reverse("orders:rate", args=[order.public_id]), {"rating": 2, "tags": ["cold"]})
        notify.assert_called_once()
        self.assertIn("Sovuq keldi", notify.call_args[0][0])

    def test_stranger_cannot_rate(self):
        order = self.place()
        order.set_status(Order.Status.DELIVERED)
        res = post(self.client_class(), reverse("orders:rate", args=[order.public_id]), {"rating": 1})
        self.assertEqual(res.status_code, 403)


class ReferralTests(FeatureBase):
    def setUp(self):
        super().setUp()
        self.site.referral_bonus = Decimal("15000")
        self.site.cashback_percent = 0
        self.site.save()
        self.friend = User.objects.create_user("dost", password="x", phone="+998935550000")

    def test_friend_and_referrer_get_bonus_once(self):
        self.assertTrue(self.customer.referral_code)
        self.client.force_login(self.friend)
        self.client.get(reverse("core:home") + f"?ref={self.customer.referral_code}")
        order = self.place(phone="+998935550000")
        self.friend.refresh_from_db()
        self.assertEqual(self.friend.referred_by_id, self.customer.pk)

        order.set_status(Order.Status.DELIVERED)
        self.friend.refresh_from_db()
        self.customer.refresh_from_db()
        self.assertEqual(self.friend.bonus_balance, Decimal("15000"))
        self.assertEqual(self.customer.bonus_balance, Decimal("15000"))

        second = self.place(phone="+998935550000")
        second.set_status(Order.Status.DELIVERED)
        self.customer.refresh_from_db()
        self.assertEqual(self.customer.bonus_balance, Decimal("15000"))  # faqat birinchi buyurtma uchun

    def test_existing_customer_and_self_referral_ignored(self):
        self.client.force_login(self.customer)
        self.client.get(reverse("core:home") + f"?ref={self.customer.referral_code}")
        self.place()
        self.customer.refresh_from_db()
        self.assertIsNone(self.customer.referred_by_id)

        self.client.force_login(self.friend)
        self.place(phone="+998935550000")  # birinchi buyurtma — kodsiz
        self.client.get(reverse("core:home") + f"?ref={self.customer.referral_code}")
        self.place(phone="+998935550000")
        self.friend.refresh_from_db()
        self.assertIsNone(self.friend.referred_by_id)  # eski mijoz endi bog'lanmaydi


@override_settings(RATELIMIT_ENABLED=True)
class RateLimitTests(FeatureBase):
    def test_place_order_is_rate_limited(self):
        codes = [post(self.client, reverse("orders:place"), {"items": []}).status_code for _i in range(12)]
        self.assertEqual(codes[:10], [400] * 10)
        self.assertEqual(codes[10:], [429, 429])


class SeoPwaTests(FeatureBase):
    def test_product_page_and_seo_files(self):
        res = self.client.get(reverse("catalog:product", args=[self.product.slug]))
        self.assertEqual(res.status_code, 200)
        html = res.content.decode()
        self.assertIn('"@type": "Product"', html)
        self.assertIn('property="og:type" content="product"', html)
        self.assertIn('rel="canonical"', html)
        self.assertEqual(self.client.get(reverse("catalog:product", args=["yoq"])).status_code, 404)

        sitemap = self.client.get("/sitemap.xml").content.decode()
        self.assertIn(f"/menu/{self.product.slug}/", sitemap)
        self.assertIn(f"/ru/menu/{self.product.slug}/", sitemap)
        robots = self.client.get("/robots.txt").content.decode()
        self.assertIn("Disallow: /dashboard/", robots)
        self.assertIn("Sitemap:", robots)
        self.assertIn('"@type": "Restaurant"', self.client.get(reverse("core:home")).content.decode())

    def test_pwa_files(self):
        manifest = self.client.get("/manifest.webmanifest").json()
        self.assertEqual(manifest["display"], "standalone")
        sw = self.client.get("/sw.js")
        self.assertEqual(sw["Service-Worker-Allowed"], "/")
        self.assertIn("addEventListener(\"push\"", sw.content.decode())
        self.assertEqual(self.client.get("/offline/").status_code, 200)
        self.assertEqual(self.client.get("/healthz/").json()["ok"], True)


class HalfComboUpsellTests(FeatureBase):
    def setUp(self):
        super().setUp()
        from apps.catalog.models import Category, ComboItem, Ingredient, Product, ProductSize, RecipeItem

        self.cat = self.product.category
        self.marg = Product.objects.create(slug="marg", name_uz="Margarita", name_en="Margarita", category=self.cat, image="products/x.webp")
        self.marg_size = ProductSize.objects.create(product=self.marg, size_cm=28, price=Decimal("90000"), is_default=True)
        drinks = Category.objects.create(slug="drinks", name_uz="Ichimliklar", name_en="Drinks")
        self.cola = Product.objects.create(slug="cola", name_uz="Kola", name_en="Cola", category=drinks, image="products/x.webp")
        self.cola_size = ProductSize.objects.create(product=self.cola, label="0.5 L", price=Decimal("10000"))
        self.combo = Product.objects.create(slug="duo", name_uz="Duo", name_en="Duo", category=self.cat, image="products/x.webp")
        self.combo_size = ProductSize.objects.create(product=self.combo, label="Set", price=Decimal("150000"))
        ComboItem.objects.create(combo=self.combo, item=self.product, size=self.size, quantity=2)
        ComboItem.objects.create(combo=self.combo, item=self.cola, quantity=2)
        self.dough_ing = Ingredient.objects.create(name="Dough", price=0)
        from apps.catalog.models import IngredientStock

        IngredientStock.objects.create(branch=self.branch, ingredient=self.dough_ing, stock=Decimal("100"))
        RecipeItem.objects.create(product=self.product, ingredient=self.dough_ing, quantity=Decimal("10"))
        RecipeItem.objects.create(product=self.marg, ingredient=self.dough_ing, quantity=Decimal("20"))

    def test_half_and_half_price_and_inventory(self):
        from apps.catalog.inventory import order_consumption

        item = {"productId": self.product.pk, "sizeId": self.size.pk, "qty": 1, "halfProductId": self.marg.pk, "dough": "thin"}
        order = self.place(items=[item])
        line = order.items.get()
        self.assertEqual(line.base_price, Decimal("90000"))  # qimmatroq yarmi
        self.assertEqual((line.half_product_id, line.dough), (self.marg.pk, "thin"))
        self.assertEqual(line.product_name, "Pepperoni / Margarita")
        self.assertIn("Yupqa xamir", line.notes)
        self.assertEqual(order_consumption(order)[self.dough_ing.pk], Decimal("15"))  # 10/2 + 20/2

    def test_half_and_half_rejects_extras_and_combos(self):
        bad = [
            {"productId": self.product.pk, "sizeId": self.size.pk, "qty": 1, "halfProductId": self.marg.pk, "ingredientIds": [self.cheese.pk]},
            {"productId": self.product.pk, "sizeId": self.size.pk, "qty": 1, "halfProductId": self.product.pk},
        ]
        for item in bad:
            res = post(self.client, reverse("orders:place"), self.data(items=[item]))
            self.assertEqual(res.status_code, 400, item)

    def test_combo_components_inventory_and_stop_list(self):
        from apps.catalog.inventory import order_consumption

        order = self.place(items=[{"productId": self.combo.pk, "sizeId": self.combo_size.pk, "qty": 1}])
        line = order.items.get()
        self.assertEqual(line.base_price, Decimal("150000"))
        self.assertEqual(line.components, ["2 × Pepperoni 28 sm", "2 × Cola 0.5 L"])
        self.assertEqual(order_consumption(order)[self.dough_ing.pk], Decimal("20"))  # 2 pitsa × 10

        self.cola.is_available = False  # tarkibidagi taom tugadi → kombo ham buyurtma qilinmaydi
        self.cola.save()
        res = post(self.client, reverse("orders:place"), self.data(items=[{"productId": self.combo.pk, "sizeId": self.combo_size.pk, "qty": 1}]))
        self.assertEqual(res.status_code, 400)

    def test_upsell_shows_only_drinks_and_sides(self):
        from .services import upsell_items

        self.assertEqual([u["productId"] for u in upsell_items()], [self.cola.pk])


@override_settings(VAPID_PUBLIC_KEY="pub", VAPID_PRIVATE_KEY="priv")
class PushTests(FeatureBase):
    SUB = {"endpoint": "https://push.example.com/abc", "keys": {"p256dh": "key", "auth": "auth"}}

    def test_guest_subscribes_to_own_order_and_gets_status_push(self):
        from apps.notifications import push

        from .models import PushSubscription

        order = self.place()
        res = post(self.client_class(), reverse("orders:push_subscribe"), {"subscription": self.SUB, "order": str(order.public_id)})
        self.assertEqual(res.status_code, 404)  # begona brauzer
        res = post(self.client, reverse("orders:push_subscribe"), {"subscription": self.SUB, "order": str(order.public_id)})
        self.assertEqual(res.status_code, 200, res.content)
        sub = PushSubscription.objects.get()  # kirgan mijoz — barcha buyurtmalariga bitta obuna
        self.assertEqual((sub.user_id, sub.order_id), (self.customer.pk, None))

        order.status = Order.Status.COOKING
        order.save()
        with mock.patch("pywebpush.webpush") as webpush:
            self.assertEqual(push._send_for_order(order.pk), 1)
        payload = json.loads(webpush.call_args.kwargs["data"])
        self.assertIn(str(order.pk), payload["title"])
        self.assertIn(str(order.public_id), payload["url"])

    def test_gone_subscription_is_deleted(self):
        from pywebpush import WebPushException

        from apps.notifications import push

        from .models import PushSubscription

        order = self.place()
        sub = PushSubscription.objects.create(order=order, endpoint=self.SUB["endpoint"], p256dh="k", auth="a")
        gone = WebPushException("gone", response=mock.Mock(status_code=410))
        with mock.patch("pywebpush.webpush", side_effect=gone):
            self.assertFalse(push.send(sub, {"title": "x"}))
        self.assertFalse(PushSubscription.objects.exists())

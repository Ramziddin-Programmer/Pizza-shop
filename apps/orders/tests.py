"""
Checkout testlari: buyurtma turlari, avtomatik chegirmalar (olib ketish, Baxtli soatlar), xaritadan manzil
va yetkazish narxi, promokod, keshbek, buyurtma berish, xodimlar paneli (Aksiyalar, kuryer).

    python manage.py test apps
"""
import json
from datetime import datetime, time
from decimal import Decimal
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone, translation

from apps.accounts.models import BonusTransaction
from apps.branches.models import Branch, CourierLocation
from apps.catalog.models import Category, Ingredient, Product, ProductSize
from apps.core.models import SiteSettings

from .models import AbandonedCart, DeliveryTariff, HappyHour, Order, PromoBroadcast, PromoCode
from .services import CheckoutError, build_quote, place_order, save_cart_snapshot

User = get_user_model()
TZ = timezone.get_current_timezone()
# 2026-12-02 — chorshanba (weekday=2), 13:00 Toshkent vaqti
WED_13 = timezone.make_aware(datetime(2026, 12, 2, 13, 0), TZ)
KITCHEN = (Decimal("41.311081"), Decimal("69.240562"))
NEAR = {"lat": 41.32, "lng": 69.25, "address": "Amir Temur ko'chasi, 1"}  # ~1.6 km
FAR = {"lat": 41.60, "lng": 69.80, "address": "Juda uzoq"}


class CheckoutBase(TestCase):
    def setUp(self):
        translation.activate("en")
        self.site = SiteSettings.load()
        self.site.restaurant_lat, self.site.restaurant_lng = KITCHEN
        self.site.takeaway_discount_percent = 10
        self.site.opening_time, self.site.closing_time = time(0, 0), time(23, 59)
        self.site.save()
        for km, price in [(3, 10000), (7, 15000), (15, 25000)]:
            DeliveryTariff.objects.create(max_distance_km=km, price=price)
        cat = Category.objects.create(slug="meat", name_uz="Go'shtli", name_en="Meat")
        self.product = Product.objects.create(slug="pep", name_uz="Pepperoni", name_en="Pepperoni", category=cat, image="products/x.webp")
        self.size = ProductSize.objects.create(product=self.product, size_cm=28, price=Decimal("80000"), is_default=True)
        self.cheese = Ingredient.objects.create(name="Cheese", price=Decimal("10000"))
        self.product.allowed_ingredients.add(self.cheese)
        self.customer = User.objects.create_user("aziz", password="x", phone="+998901112233", first_name="Aziz", telegram_id=111)
        # Ko'p filial: buyurtmalar eng yaqin filialga tushadi, xodimlar shu filialga biriktiriladi
        self.branch = Branch.objects.create(
            name="Markaziy", address="Test", latitude=KITCHEN[0], longitude=KITCHEN[1],
            opening_time=time(0, 0), closing_time=time(23, 59),
        )

    def gps(self, courier, lat=KITCHEN[0], lng=KITCHEN[1]):
        """Kuryerning yangi GPS nuqtasi (Online bo'lish va avtomatik taqsimlash uchun shart)."""
        CourierLocation.objects.update_or_create(courier=courier, defaults={"latitude": lat, "longitude": lng, "accuracy": 10, "updated_at": timezone.now()})

    def items(self, qty=2, extras=()):
        return [{"productId": self.product.pk, "sizeId": self.size.pk, "ingredientIds": list(extras), "qty": qty}]

    def data(self, **extra):
        return {"items": self.items(), "orderType": "delivery", "location": NEAR, "phone": "90 111 22 33", "name": "Aziz", "payment": "cash", **extra}


class QuoteTests(CheckoutBase):
    def test_subtotal_uses_database_prices_and_delivery_by_distance(self):
        q = build_quote(self.data(items=self.items(qty=2, extras=[self.cheese.pk])), at=WED_13)
        self.assertEqual(q.subtotal, Decimal("180000"))  # (80 000 + 10 000) × 2
        self.assertLess(q.distance_km, 3)
        self.assertEqual(q.delivery_price, Decimal("10000"))
        self.assertEqual(q.total, Decimal("190000"))
        self.assertEqual(q.errors, {})

    def test_delivery_needs_location_and_zone(self):
        self.assertIn("location", build_quote(self.data(location=None), at=WED_13).errors)
        far = build_quote(self.data(location=FAR), at=WED_13)
        self.assertIn("location", far.errors)
        self.assertEqual(far.delivery_price, 0)

    def test_takeaway_discount_is_automatic(self):
        q = build_quote(self.data(orderType="pickup", location=None), at=WED_13)
        self.assertEqual(q.auto_discount, Decimal("16000"))  # 10% × 160 000
        self.assertEqual(q.auto_discount_kind, "takeaway")
        self.assertEqual(q.delivery_price, 0)
        self.assertEqual(q.total, Decimal("144000"))

    def test_happy_hour_window_weekday_and_best_discount(self):
        HappyHour.objects.create(title="Lunch", start_time=time(12), end_time=time(15), discount_percent=20, weekdays=[2])
        q = build_quote(self.data(orderType="pickup", location=None), at=WED_13)
        self.assertEqual(q.auto_discount_kind, "happy_hour")  # 20% > olib ketish 10% — qo'shilmaydi
        self.assertEqual(q.auto_discount, Decimal("32000"))
        # Boshqa kun yoki soat — Baxtli soatlar ishlamaydi, olib ketish chegirmasi qoladi
        thursday = timezone.make_aware(datetime(2026, 12, 3, 13, 0), TZ)
        evening = timezone.make_aware(datetime(2026, 12, 2, 16, 0), TZ)
        for at in (thursday, evening):
            self.assertEqual(build_quote(self.data(orderType="pickup", location=None), at=at).auto_discount_kind, "takeaway")

    def test_happy_hour_order_types_and_overnight(self):
        hh = HappyHour.objects.create(title="Night", start_time=time(22), end_time=time(2), discount_percent=15, weekdays=[2], order_types=["delivery"])
        thu_1am = timezone.make_aware(datetime(2026, 12, 3, 1, 0), TZ)  # chorshanba kechasining davomi
        self.assertTrue(hh.is_running(thu_1am, "delivery"))
        self.assertFalse(hh.is_running(thu_1am, "table"))
        self.assertFalse(hh.is_running(timezone.make_aware(datetime(2026, 12, 4, 1, 0), TZ), "delivery"))  # payshanba kechasi
        hh.is_active = False
        hh.save()
        self.assertFalse(hh.is_running(thu_1am, "delivery"))

    def test_promo_code_and_free_delivery(self):
        PromoCode.objects.create(code="FREE", discount_type=PromoCode.DiscountType.FREE_DELIVERY)
        PromoCode.objects.create(code="MINUS10", discount_type=PromoCode.DiscountType.PERCENT, value=10)
        q = build_quote(self.data(promoCode="free"), self.customer, at=WED_13)
        self.assertEqual((q.delivery_price, q.promo.code), (0, "FREE"))
        q = build_quote(self.data(promoCode="MINUS10"), self.customer, at=WED_13)
        self.assertEqual(q.promo_discount, Decimal("16000"))
        self.assertIn("promoCode", build_quote(self.data(promoCode="NOPE"), self.customer, at=WED_13).errors)

    def test_cashback_limited_by_percent_and_balance(self):
        BonusTransaction.apply(self.customer, Decimal("500000"), BonusTransaction.Type.MANUAL)
        q = build_quote(self.data(useBonus=True), self.customer, at=WED_13)
        self.assertEqual(q.bonus_used, Decimal("85000"))  # 50% × (160 000 + 10 000)
        self.assertEqual(q.total, Decimal("85000"))
        self.assertEqual(build_quote(self.data(useBonus=True), at=WED_13).bonus_used, 0)  # mehmon

    def test_unavailable_dish_is_rejected(self):
        self.product.is_available = False
        self.product.save()
        with self.assertRaises(CheckoutError):
            build_quote(self.data(), at=WED_13)


class PlaceOrderTests(CheckoutBase):
    def test_delivery_order_saves_gps_and_snapshot(self):
        with self.captureOnCommitCallbacks(execute=True):
            order = place_order(self.data(comment="Call me", addressDetails="2-podyezd"), self.customer, now=WED_13)
        self.assertEqual(order.status, Order.Status.ACCEPTED)
        self.assertEqual((order.latitude, order.longitude), (Decimal("41.320000"), Decimal("69.250000")))
        self.assertEqual(order.phone, "+998901112233")
        self.assertEqual(order.total, Decimal("170000"))
        self.assertEqual(order.items.get().quantity, 2)
        self.assertIn("yandex", order.map_links)

    def test_online_payment_waits_and_bonus_is_spent(self):
        BonusTransaction.apply(self.customer, Decimal("20000"), BonusTransaction.Type.MANUAL)
        AbandonedCart.objects.create(user=self.customer, items=[{"name": "x", "qty": 1}])
        order = place_order(self.data(payment="payme", useBonus=True), self.customer, now=WED_13)
        self.assertEqual(order.status, Order.Status.PENDING_PAYMENT)
        self.assertEqual(order.bonus_used, Decimal("20000"))
        self.customer.refresh_from_db()
        self.assertEqual(self.customer.bonus_balance, 0)
        self.assertFalse(AbandonedCart.objects.exists())  # buyurtma berildi — savatcha "tashlab ketilgan" emas

    def test_table_booking(self):
        data = self.data(orderType="table", location=None, table={"number": 99, "time": ""})
        with self.assertRaises(CheckoutError) as e:
            place_order(data, now=WED_13)
        self.assertEqual({"table", "tableTime"}, set(e.exception.errors) & {"table", "tableTime"})
        order = place_order({**data, "table": {"number": 4, "guests": 3, "time": "2026-12-02T19:30"}}, now=WED_13)
        self.assertEqual((order.delivery_type, order.table_number, order.guests_count), ("table", 4, 3))
        self.assertEqual(timezone.localtime(order.scheduled_at).hour, 19)
        self.assertIsNone(order.latitude)

    def test_closed_shop_and_bad_phone(self):
        self.site.accept_orders = False
        self.site.save()
        with self.assertRaises(CheckoutError) as e:
            place_order(self.data(phone="123"), now=WED_13)
        self.assertIn("phone", e.exception.errors)
        self.assertIn("form", e.exception.errors)

    def test_json_endpoints(self):
        res = self.client.post(reverse("orders:quote"), json.dumps(self.data(orderType="pickup")), content_type="application/json")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["quote"]["autoDiscountKind"], "takeaway")
        # Mehmon buyurtma bera olmaydi — brauzer "Kirish / Ro'yxatdan o'tish" oynasini ochadi
        res = self.client.post(reverse("orders:place"), json.dumps(self.data()), content_type="application/json")
        self.assertEqual(res.status_code, 401)
        self.assertTrue(res.json()["needLogin"])
        self.assertFalse(Order.objects.exists())
        self.client.force_login(self.customer)
        res = self.client.post(reverse("orders:place"), json.dumps(self.data()), content_type="application/json")
        self.assertEqual(res.status_code, 201, res.content)
        self.assertEqual(Order.objects.get().source, "website")
        res = self.client.post(reverse("orders:place"), json.dumps({"items": []}), content_type="application/json")
        self.assertEqual(res.status_code, 400)

    def test_cart_sync_for_logged_in_customer(self):
        self.client.force_login(self.customer)
        self.client.post(reverse("orders:cart_sync"), json.dumps({"items": self.items()}), content_type="application/json")
        cart = AbandonedCart.objects.get(user=self.customer)
        self.assertEqual((cart.items[0]["qty"], cart.total), (2, Decimal("160000")))
        self.client.post(reverse("orders:cart_sync"), json.dumps({"items": []}), content_type="application/json")
        self.assertFalse(AbandonedCart.objects.exists())

    def test_cart_is_bound_to_user(self):
        """Savatcha mijoz ID siga bog'langan: kirganda o'zinikini oladi, mehmon va boshqa mijoz — bo'sh."""
        other = User.objects.create_user("other", password="x")
        self.client.force_login(self.customer)
        self.client.post(reverse("orders:cart_sync"), json.dumps({"items": self.items(qty=3)}), content_type="application/json")
        cfg = self.client.get(reverse("core:home")).context["checkout_config"]
        self.assertEqual(cfg["cartOwner"], self.customer.pk)
        self.assertEqual([(i["productId"], i["qty"], i["unitPrice"]) for i in cfg["cart"]], [(self.product.pk, 3, 80000.0)])

        self.client.post(reverse("accounts:logout"))
        guest = self.client.get(reverse("core:home")).context["checkout_config"]
        self.assertEqual((guest["cartOwner"], guest["cart"]), (None, []))

        self.client.force_login(other)
        self.assertEqual(self.client.get(reverse("core:home")).context["checkout_config"]["cart"], [])
        self.client.force_login(self.customer)  # qayta kirdi — savatchasi joyida
        self.assertEqual(self.client.get(reverse("core:home")).context["checkout_config"]["cart"][0]["qty"], 3)

    def test_cart_drops_unavailable_dish_but_keeps_others(self):
        from apps.catalog.models import ProductSize

        cola = Product.objects.create(slug="cola", name_uz="Kola", name_en="Cola", category=self.product.category, image="products/x.webp")
        cola_size = ProductSize.objects.create(product=cola, label="0.5 L", price=Decimal("10000"))
        self.client.force_login(self.customer)
        items = self.items(qty=1) + [{"productId": cola.pk, "sizeId": cola_size.pk, "qty": 2}]
        self.client.post(reverse("orders:cart_sync"), json.dumps({"items": items}), content_type="application/json")
        cola.is_available = False
        cola.save()
        cart = self.client.get(reverse("core:home")).context["checkout_config"]["cart"]
        self.assertEqual([i["productId"] for i in cart], [self.product.pk])

    def test_checkout_config_on_page(self):
        HappyHour.objects.create(title="Lunch", start_time=time(12), end_time=time(15), discount_percent=20)
        res = self.client.get(reverse("core:home"))
        self.assertContains(res, 'id="checkout-config"')
        self.assertContains(res, '"takeawayPercent": 10')


class StaffPanelTests(CheckoutBase):
    def setUp(self):
        super().setUp()
        self.manager = User.objects.create_user("manager", password="x", role=User.Role.MANAGER, branch=self.branch)
        self.courier = User.objects.create_user("courier", password="x", role=User.Role.COURIER, branch=self.branch)

    def test_only_manager_and_super_admin_manage_promotions(self):
        url = reverse("dashboard:promotions")
        for user, status in [(self.customer, 403), (self.courier, 403), (self.manager, 200)]:
            self.client.force_login(user)
            self.assertEqual(self.client.get(url).status_code, status, user.role)
        self.client.force_login(self.customer)
        self.client.post(url, {"action": "hh_create", "title": "Hack", "start_time": "12:00", "end_time": "15:00", "discount_percent": 90})
        self.assertFalse(HappyHour.objects.exists())

    def test_manager_creates_toggles_and_deletes_happy_hours(self):
        self.client.force_login(self.manager)
        url = reverse("dashboard:promotions")
        res = self.client.post(url, {
            "action": "hh_create", "title": "Lunch", "start_time": "12:00", "end_time": "15:00",
            "discount_percent": 20, "weekdays": ["0", "1", "2"], "order_types": ["pickup", "table"],
        })
        self.assertRedirects(res, url)
        hh = HappyHour.objects.get()
        self.assertEqual((hh.weekdays, hh.order_types, hh.created_by), ([0, 1, 2], ["pickup", "table"], self.manager))
        self.client.post(url, {"action": "hh_toggle", "id": hh.pk})
        hh.refresh_from_db()
        self.assertFalse(hh.is_active)
        self.client.post(url, {"action": "hh_delete", "id": hh.pk})
        self.assertFalse(HappyHour.objects.exists())
        # noto'g'ri forma — saqlanmaydi
        res = self.client.post(url, {"action": "hh_create", "title": "X", "start_time": "12:00", "end_time": "12:00", "discount_percent": 20})
        self.assertEqual(res.status_code, 200)
        self.assertFalse(HappyHour.objects.exists())

    def test_broadcast_audiences_and_sending(self):
        old = timezone.now() - timezone.timedelta(hours=5)
        place_order(self.data(), self.customer, now=WED_13)  # menejer xabari — faqat o'z filiali mijozlariga
        other = User.objects.create_user("begona", password="x", telegram_id=222)  # bu filialdan buyurtma bermagan
        AbandonedCart.objects.create(user=other, items=[{"name": "Pepperoni", "size": "28", "qty": 1}])
        AbandonedCart.objects.filter(user=other).update(updated_at=old)
        cart = AbandonedCart.objects.create(user=self.customer, items=[{"name": "Pepperoni", "size": "28", "qty": 2}])
        AbandonedCart.objects.filter(pk=cart.pk).update(updated_at=old)
        User.objects.create_user("notg", password="x")  # Telegramga ulanmagan — hisobga olinmaydi
        self.client.force_login(self.manager)
        sent = []
        with self.settings(TELEGRAM_BOT_TOKEN="test"), \
                mock.patch("apps.notifications.telegram.send_message", side_effect=lambda chat, text, **kw: sent.append((chat, text))), \
                mock.patch("apps.notifications.telegram.run_in_background", side_effect=lambda fn, *a: fn(*a)):
            self.client.post(reverse("dashboard:promotions"), {
                "action": "broadcast", "audience": "abandoned", "message": "{name}, {cart} kutyapti!", "min_orders": 3, "abandoned_hours": 2,
            })
        b = PromoBroadcast.objects.get()
        self.assertEqual(b.branch, self.branch)
        self.assertEqual((b.recipients, b.sent, b.failed), (1, 1, 0))
        self.assertEqual(sent, [(111, "Aziz, Pepperoni × 2 kutyapti!")])
        cart.refresh_from_db()
        self.assertIsNotNone(cart.reminded_at)  # ikkinchi marta yuborilmaydi

    def test_manager_assigns_only_online_courier_and_courier_sees_coordinates(self):
        order = place_order(self.data(), self.customer, now=WED_13)
        self.client.force_login(self.manager)
        res = self.client.get(reverse("dashboard:orders"))
        self.assertContains(res, "41.320000")
        # Offline kuryerga biriktirib bo'lmaydi
        self.client.post(reverse("dashboard:orders"), {"order": order.pk, "courier": self.courier.pk})
        order.refresh_from_db()
        self.assertIsNone(order.courier)
        self.courier.is_online = True
        self.courier.save()
        self.client.post(reverse("dashboard:orders"), {"order": order.pk, "courier": self.courier.pk})
        order.refresh_from_db()
        self.assertEqual(order.courier, self.courier)
        self.client.force_login(self.courier)
        data = self.client.get(reverse("dashboard:courier_feed")).json()
        self.assertEqual((data["orders"][0]["step"], data["orders"][0]["kitchen"]), ("pickup", True))  # hali oshxonada, lekin "Oldim" mumkin
        self.assertIn("yandex.uz/maps", data["orders"][0]["maps"]["yandex_route"])

    def test_board_status_flow_and_courier_delivers(self):
        order = place_order(self.data(), self.customer, now=WED_13)
        board = reverse("dashboard:orders")
        self.courier.is_online = True
        self.courier.save()
        self.client.force_login(self.manager)
        notified = []
        with mock.patch("apps.notifications.telegram.notify_status_change", side_effect=notified.append):
            with self.captureOnCommitCallbacks(execute=True):
                self.client.post(board, {"order": order.pk, "action": "status", "status": "cooking"})
            # kuryersiz "Kuryerga berildi" — rad etiladi
            self.client.post(board, {"order": order.pk, "action": "status", "status": "on_the_way"})
            order.refresh_from_db()
            self.assertEqual(order.status, "cooking")
            self.client.post(board, {"order": order.pk, "courier": self.courier.pk})
            with self.captureOnCommitCallbacks(execute=True):
                self.client.post(board, {"order": order.pk, "action": "status", "status": "ready"})

            act = reverse("dashboard:courier_action")
            # boshqa kuryer bu buyurtmaga tegolmaydi
            other = User.objects.create_user("courier2", password="x", role=User.Role.COURIER, branch=self.branch)
            self.client.force_login(other)
            res = self.client.post(act, json.dumps({"action": "picked", "order": order.pk}), content_type="application/json")
            self.assertEqual(res.status_code, 404)

            self.client.force_login(self.courier)
            for action in ("picked", "go"):
                with self.captureOnCommitCallbacks(execute=True):
                    res = self.client.post(act, json.dumps({"action": action, "order": order.pk}), content_type="application/json")
                self.assertEqual(res.status_code, 200, res.content)
            order.refresh_from_db()
            self.assertEqual(order.status, "on_the_way")
            self.assertIsNotNone(order.picked_up_at)
            with self.captureOnCommitCallbacks(execute=True):
                res = self.client.post(act, json.dumps({"action": "delivered", "order": order.pk, "tip": 5000, "code": order.delivery_code}), content_type="application/json")
        order.refresh_from_db()
        self.assertEqual((order.status, order.courier_tip), ("delivered", Decimal("5000")))
        self.assertEqual(res.json()["report"]["tips"], 5000)
        self.assertEqual(notified, [order.pk] * 4)  # cooking, ready, on_the_way, delivered
        # kuryer emas — doskaga kira olmaydi
        self.assertEqual(self.client.post(board, {"order": order.pk, "action": "status", "status": "cancelled"}).status_code, 403)

    def test_manager_cancels_order(self):
        order = place_order(self.data(), self.customer, now=WED_13)
        self.client.force_login(self.manager)
        # Sababsiz bekor qilinmaydi
        self.client.post(reverse("dashboard:orders"), {"order": order.pk, "action": "status", "status": "cancelled"})
        order.refresh_from_db()
        self.assertEqual(order.status, "accepted")
        self.client.post(reverse("dashboard:orders"), {"order": order.pk, "action": "status", "status": "cancelled",
                                                       "reason": "Mijoz javob bermadi"})
        order.refresh_from_db()
        self.assertEqual(order.status, "cancelled")
        self.assertIn("Mijoz javob bermadi", order.status_history.order_by("-pk").first().note)
        res = self.client.get(reverse("dashboard:orders"))
        self.assertContains(res, "Recently closed" if translation.get_language() == "en" else f"#{order.pk}")


class OrderMoneyEffectsTests(TestCase):
    """Yetkazildi → keshbek + naqd "To'langan"; Bekor qilindi → sarflangan bonus qaytadi."""

    def setUp(self):
        site = SiteSettings.load()
        site.cashback_percent = 5
        site.save()
        self.user = User.objects.create_user("client", password="x", phone="+998901234567")
        BonusTransaction.apply(self.user, Decimal("20000"), BonusTransaction.Type.MANUAL)

    def make_order(self, **kw):
        defaults = dict(user=self.user, customer_name="Ali", phone="+998901234567", total=Decimal("90000"), bonus_used=Decimal("10000"))
        defaults.update(kw)
        order = Order.objects.create(**defaults)
        if order.user and order.bonus_used:
            BonusTransaction.apply(order.user, -order.bonus_used, BonusTransaction.Type.SPEND, order=order)
        return order

    def test_delivered_awards_cashback_once_and_marks_cash_paid(self):
        order = self.make_order()
        self.assertEqual(self.user.bonus_balance, Decimal("10000"))
        order.set_status(Order.Status.DELIVERED)
        order.refresh_from_db()
        self.user.refresh_from_db()
        self.assertEqual(order.payment_status, Order.PaymentStatus.PAID)
        self.assertEqual(order.bonus_earned, Decimal("4500"))  # 5% × 90 000
        self.assertEqual(self.user.bonus_balance, Decimal("14500"))
        order._apply_status_effects(Order.Status.DELIVERED)  # qayta chaqirilsa ham ikki marta berilmaydi
        self.user.refresh_from_db()
        self.assertEqual(self.user.bonus_balance, Decimal("14500"))

    def test_online_payment_not_marked_paid_and_guest_gets_no_cashback(self):
        order = self.make_order(payment_method=Order.PaymentMethod.PAYME)
        order.set_status(Order.Status.DELIVERED)
        order.refresh_from_db()
        self.assertEqual(order.payment_status, Order.PaymentStatus.UNPAID)
        guest = self.make_order(user=None, bonus_used=Decimal("0"))
        guest.set_status(Order.Status.DELIVERED)
        guest.refresh_from_db()
        self.assertEqual((guest.bonus_earned, guest.payment_status), (Decimal("0"), Order.PaymentStatus.PAID))

    def test_cancel_refunds_spent_bonus_once(self):
        order = self.make_order()
        order.set_status(Order.Status.CANCELLED)
        self.user.refresh_from_db()
        self.assertEqual(self.user.bonus_balance, Decimal("20000"))
        order._apply_status_effects(Order.Status.CANCELLED)
        self.user.refresh_from_db()
        self.assertEqual(self.user.bonus_balance, Decimal("20000"))
        self.assertEqual(order.bonus_earned, Decimal("0"))

    def test_customer_message_mentions_cashback(self):
        from apps.notifications.telegram import customer_status_text

        order = self.make_order()
        order.set_status(Order.Status.DELIVERED)
        order.refresh_from_db()
        self.assertIn("+4 500", customer_status_text(order))


class OrderPrivacyScopeTests(TestCase):
    """Manzil va kuryer xaritasi: faqat egasi, biriktirilgan kuryer yoki shu filial xodimi."""

    def setUp(self):
        import uuid
        from types import SimpleNamespace
        self.b1 = Branch.objects.create(name="A", address="x", latitude=41.3, longitude=69.2)
        self.b2 = Branch.objects.create(name="B", address="y", latitude=41.4, longitude=69.3)
        self.owner = User.objects.create_user("own", password="x", phone="+998900000001")
        self.order = SimpleNamespace(user_id=self.owner.pk, public_id=uuid.uuid4(), branch_id=self.b1.pk, courier_id=None)

    def check(self, user):
        from django.contrib.auth.models import AnonymousUser
        from django.test import RequestFactory
        from apps.orders.views import can_view_private
        req = RequestFactory().get("/")
        req.session = {}
        req.user = user or AnonymousUser()
        return can_view_private(req, self.order)

    def test_scope(self):
        def mk(name, role, branch):
            return User.objects.create_user(name, password="x", role=role, branch=branch)
        same = mk("m1", User.Role.MANAGER, self.b1)
        other = mk("m2", User.Role.MANAGER, self.b2)
        other_courier = mk("c2", User.Role.COURIER, self.b2)
        admin = mk("sa", User.Role.SUPER_ADMIN, None)
        stranger = User.objects.create_user("s", password="x", phone="+998900000002")
        self.assertTrue(self.check(self.owner))
        self.assertTrue(self.check(same))
        self.assertTrue(self.check(admin))
        self.assertFalse(self.check(other))
        self.assertFalse(self.check(other_courier))
        self.assertFalse(self.check(stranger))
        self.assertFalse(self.check(None))
        self.order.courier_id = other_courier.pk
        self.assertTrue(self.check(other_courier))


@override_settings(CUSTOMER_TELEGRAM_ONLY=True)
class TelegramOnlyReloadTests(CheckoutBase):
    """Telegram orqali kirgach sahifa yangilanadi: savatcha va faol buyurtmani kuzatish paneli saqlanib qoladi."""

    def setUp(self):
        super().setUp()
        self.customer.phone_verified_at = timezone.now()
        self.customer.save(update_fields=["phone_verified_at"])
        self.client.force_login(self.customer)

    def test_cart_and_track_bar_survive_reload(self):
        order = place_order(self.data(), self.customer)
        save_cart_snapshot(self.customer, self.items(qty=3))
        res = self.client.get(reverse("core:home"))  # Telegram kirishidan keyingi location.reload()
        self.assertContains(res, reverse("orders:track", args=[order.public_id]))
        cfg = res.context["checkout_config"]
        self.assertEqual(cfg["cartOwner"], self.customer.pk)
        self.assertEqual(cfg["cart"][0]["qty"], 3)
        self.assertContains(res, 'readonly x-model="$store.checkout.phone"')

"""
2-bosqich testlari: ombor (retsept, ayirish, avto stop-list, kirim), oshxona ekrani, kuryer (online, qadamlar,
hisobot), menejer (kuryerlar holati, biriktirish, 2+1 / Baxtli soatlar), Telegram (kuryerga lokatsiya),
tadbir arizasi va bosh sahifa elementlari.
"""
import json
from datetime import time, timedelta
from decimal import Decimal
from unittest import mock

from django.core.cache import cache
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from apps.catalog import inventory
from apps.branches.models import Branch
from apps.catalog.models import BranchProductStop, Ingredient, IngredientStock, Product, RecipeItem
from apps.core.models import Event, EventRequest
from apps.notifications import telegram

from .models import HappyHour, Order
from .services import CheckoutError, build_quote, place_order
from .tests import WED_13, CheckoutBase, User


def post(client, url, body):
    return client.post(url, json.dumps(body), content_type="application/json")


class Stage2Base(CheckoutBase):
    def setUp(self):
        super().setUp()
        cache.clear()
        self.dough = Ingredient.objects.create(name="Dough", price=0)
        IngredientStock.objects.create(branch=self.branch, ingredient=self.dough, stock=Decimal("1000"), low_stock_threshold=Decimal("100"))
        IngredientStock.objects.create(branch=self.branch, ingredient=self.cheese, stock=Decimal("100"))
        self.cheese.extra_portion = Decimal("30")
        self.cheese.save()
        RecipeItem.objects.create(product=self.product, ingredient=self.dough, quantity=Decimal("250"))
        RecipeItem.objects.create(product=self.product, size=self.size, ingredient=self.cheese, quantity=Decimal("20"))
        self.cook = User.objects.create_user("cook", password="x", role=User.Role.COOK, branch=self.branch)
        self.manager = User.objects.create_user("mgr", password="x", role=User.Role.MANAGER, branch=self.branch)
        self.courier = User.objects.create_user("kur", password="x", role=User.Role.COURIER, branch=self.branch, courier_tg_id=555, is_online=True)

    def stock(self, ingredient, branch=None):
        return IngredientStock.objects.get(branch=branch or self.branch, ingredient=ingredient).stock


class InventoryTests(Stage2Base):
    def test_consumption_by_recipe_size_and_extras(self):
        order = place_order(self.data(items=self.items(qty=2, extras=[self.cheese.pk])), self.customer, now=WED_13)
        need = inventory.order_consumption(order)
        self.assertEqual(need[self.dough.pk], Decimal("500"))  # 250 × 2
        self.assertEqual(need[self.cheese.pk], Decimal("100"))  # (20 retsept + 30 qo'shimcha) × 2

    def test_cooking_deducts_once_from_order_branch_and_stops_dish_there(self):
        other = Branch.objects.create(name="Chilonzor", address="B", latitude=41.28, longitude=69.20,
                                      opening_time=time(0, 0), closing_time=time(23, 59))
        IngredientStock.objects.create(branch=other, ingredient=self.cheese, stock=Decimal("100"))
        order = place_order(self.data(items=self.items(qty=2, extras=[self.cheese.pk])), self.customer, now=WED_13)
        self.assertEqual(order.branch, self.branch)
        with mock.patch.object(telegram, "notify_staff") as alert:
            order.set_status(Order.Status.COOKING)  # oshpaz pishira boshladi → retsept bo'yicha ayriladi
            order.set_status(Order.Status.READY)  # qayta ayirmaydi
        self.assertEqual((self.stock(self.dough), self.stock(self.cheese)), (Decimal("500"), Decimal("0")))
        self.assertEqual(self.stock(self.cheese, other), Decimal("100"))  # boshqa filial ombori tegilmadi
        self.assertIn("tugadi", alert.call_args[0][0])
        # Shu filialda stop-list, umumiy "Mavjud" o'zgarmaydi, boshqa filialda buyurtma qilsa bo'ladi
        self.assertTrue(BranchProductStop.objects.filter(branch=self.branch, product=self.product).exists())
        self.assertFalse(BranchProductStop.objects.filter(branch=other, product=self.product).exists())
        self.product.refresh_from_db()
        self.assertTrue(self.product.is_available)
        q = build_quote(self.data(), self.customer, at=WED_13)
        self.assertIn("temporarily unavailable", q.errors["items"])

        # Kirim → taom shu filial menyusiga o'zi qaytadi
        _stock, back = inventory.restock(self.branch, self.cheese, Decimal("500"))
        self.assertEqual(back, [self.product])
        self.assertFalse(BranchProductStop.objects.filter(branch=self.branch).exists())

    def test_pizza_recipe_writes_off_exact_amount(self):
        tomato = Ingredient.objects.create(name="Tomato", price=0)
        IngredientStock.objects.create(branch=self.branch, ingredient=tomato, stock=Decimal("1000"))
        RecipeItem.objects.create(product=self.product, ingredient=tomato, quantity=Decimal("300"))  # 1 pitsa — 300 g
        order = place_order(self.data(items=self.items(qty=1)), self.customer, now=WED_13)
        order.set_status(Order.Status.COOKING)
        self.assertEqual(self.stock(tomato), Decimal("700"))

    def test_checkout_does_not_oversell_reserved_stock(self):
        # 100 g pishloq: har pitsaga 20 g → 5 ta. 4 tasi qabul qilingan (hali pishirilmagan) — 2 tasi yetmaydi
        IngredientStock.objects.filter(ingredient=self.dough).update(stock=Decimal("10000"))
        place_order(self.data(items=self.items(qty=4)), self.customer, now=WED_13)
        q = build_quote(self.data(items=self.items(qty=2)), self.customer, at=WED_13)
        self.assertIn("not have enough ingredients", q.errors["items"])
        self.assertIn("Pepperoni", q.errors["items"])
        self.assertNotIn("items", build_quote(self.data(items=self.items(qty=1)), self.customer, at=WED_13).errors)
        with self.assertRaises(CheckoutError):
            place_order(self.data(items=self.items(qty=2)), self.customer, now=WED_13)

    def test_manual_stop_list_is_not_touched_by_restock(self):
        self.product.is_available = False
        self.product.save()
        self.cheese.is_available = False
        self.cheese.save()
        inventory.restock(self.branch, self.cheese, Decimal("10"))
        self.product.refresh_from_db()
        self.cheese.refresh_from_db()
        self.assertFalse(self.product.is_available)
        self.assertFalse(self.cheese.is_available)

    def test_inventory_page_manager_only_own_branch(self):
        other = Branch.objects.create(name="Chilonzor", address="B", latitude=41.28, longitude=69.20)
        IngredientStock.objects.create(branch=other, ingredient=self.dough, stock=Decimal("5"))
        self.client.force_login(self.manager)
        url = reverse("dashboard:inventory")
        self.assertContains(self.client.get(url), "Dough")
        self.client.post(url, {"id": self.dough.pk, "action": "add", "amount": "250"})
        self.assertEqual(self.stock(self.dough), Decimal("1250"))
        self.client.post(url, {"id": self.dough.pk, "action": "set", "amount": "40"})
        self.assertEqual(self.stock(self.dough), Decimal("40"))
        self.client.post(url, {"id": self.dough.pk, "action": "threshold", "amount": "60"})
        self.assertEqual(IngredientStock.objects.get(branch=self.branch, ingredient=self.dough).low_stock_threshold, Decimal("60"))
        # Boshqa filial omborini o'zgartirib bo'lmaydi (branch parametri e'tiborga olinmaydi)
        self.client.post(url, {"id": self.dough.pk, "action": "set", "amount": "999", "branch": other.pk})
        self.assertEqual(self.stock(self.dough, other), Decimal("5"))
        self.assertEqual(self.stock(self.dough), Decimal("999"))
        # Retseptni faqat Super Admin o'zgartiradi
        self.client.post(url, {"action": "recipe_save", "product": self.product.pk, "ingredient": self.dough.pk, "quantity": "1"})
        self.assertEqual(RecipeItem.objects.get(product=self.product, ingredient=self.dough, size=None).quantity, Decimal("250"))
        self.client.force_login(self.cook)
        self.assertEqual(self.client.get(url).status_code, 403)

    def test_super_admin_edits_recipes(self):
        admin = User.objects.create_user("sa", password="x", role=User.Role.SUPER_ADMIN)
        self.client.force_login(admin)
        url = reverse("dashboard:inventory")
        self.assertContains(self.client.get(url), "Recipes")
        self.client.post(url, {"action": "recipe_save", "product": self.product.pk, "size": self.size.pk,
                               "ingredient": self.dough.pk, "quantity": "300"})
        row = RecipeItem.objects.get(product=self.product, size=self.size, ingredient=self.dough)
        self.assertEqual(row.quantity, Decimal("300"))
        self.client.post(url, {"action": "recipe_delete", "id": row.pk})
        self.assertFalse(RecipeItem.objects.filter(pk=row.pk).exists())


class KitchenTests(Stage2Base):
    def test_feed_start_ready_and_permissions(self):
        order = place_order(self.data(), self.customer, now=WED_13)
        self.client.force_login(self.courier)
        self.assertEqual(self.client.get(reverse("dashboard:kitchen_feed")).status_code, 403)
        self.client.force_login(self.cook)
        page = self.client.get(reverse("dashboard:kitchen"))
        self.assertContains(page, "kitchenBoard")
        feed = self.client.get(reverse("dashboard:kitchen_feed")).json()
        self.assertEqual(feed["queue"][0]["id"], order.pk)
        self.assertEqual(feed["queue"][0]["items"][0]["qty"], 2)

        url = reverse("dashboard:kitchen_action")
        res = post(self.client, url, {"order": order.pk, "action": "start"})
        self.assertEqual(res.json()["queue"][0]["status"], "cooking")
        self.assertIsNotNone(res.json()["queue"][0]["cookingAt"])
        with self.captureOnCommitCallbacks(execute=True), mock.patch.object(telegram, "notify_status_change"):
            res = post(self.client, url, {"order": order.pk, "action": "ready"})
        self.assertEqual(res.json()["queue"], [])
        self.assertEqual(res.json()["ready"][0]["id"], order.pk)
        order.refresh_from_db()
        self.assertEqual(order.status, "ready")
        self.assertEqual(order.status_history.last().changed_by, self.cook)
        # Qayta bosish — 409
        self.assertEqual(post(self.client, url, {"order": order.pk, "action": "ready"}).status_code, 409)

    def test_far_preorder_goes_to_upcoming(self):
        order = place_order(self.data(), self.customer, now=WED_13)
        order.scheduled_at = timezone.now() + timedelta(hours=3)
        order.save()
        self.client.force_login(self.cook)
        feed = self.client.get(reverse("dashboard:kitchen_feed")).json()
        self.assertEqual((feed["queue"], feed["upcoming"][0]["id"]), ([], order.pk))

    def test_cook_login_lands_on_kitchen(self):
        self.client.force_login(self.cook)
        self.assertEqual(self.client.get(reverse("dashboard:cook_home")).status_code, 200)


class CourierTests(Stage2Base):
    def test_offline_courier_cannot_get_orders(self):
        order = place_order(self.data(), self.customer, now=WED_13)
        self.client.force_login(self.courier)
        res = post(self.client, reverse("dashboard:courier_action"), {"action": "offline"})
        self.assertFalse(res.json()["online"])
        self.client.force_login(self.manager)
        res = post(self.client, reverse("dashboard:manager_action"), {"action": "assign", "order": order.pk, "courier": self.courier.pk})
        self.assertEqual(res.status_code, 409)
        order.refresh_from_db()
        self.assertIsNone(order.courier)

    def test_steps_order_and_daily_report(self):
        order = place_order(self.data(payment="cash"), self.customer, now=WED_13)
        order.courier = self.courier
        order.save()
        self.client.force_login(self.courier)
        act = reverse("dashboard:courier_action")
        # Yo'lda bo'lmagan buyurtmani "Keldim" / "Yetkazildi" qilib bo'lmaydi
        self.assertEqual(post(self.client, act, {"action": "arrived", "order": order.pk}).status_code, 409)
        self.assertEqual(post(self.client, act, {"action": "delivered", "order": order.pk}).status_code, 409)
        feed = self.client.get(reverse("dashboard:courier_feed")).json()["orders"][0]
        self.assertEqual((feed["step"], feed["kitchen"]), ("pickup", True))
        # Oshxona "Tayyor" bosmagan bo'lsa ham kuryer "Oldim" bosa oladi → tayyor
        self.assertEqual(post(self.client, act, {"action": "picked", "order": order.pk}).status_code, 200)
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.READY)
        self.assertEqual(self.client.get(reverse("dashboard:courier_feed")).json()["orders"][0]["step"], "go")
        post(self.client, act, {"action": "go", "order": order.pk})
        self.assertEqual(self.client.get(reverse("dashboard:courier_feed")).json()["orders"][0]["step"], "arrive")
        post(self.client, act, {"action": "arrived", "order": order.pk})
        self.assertEqual(self.client.get(reverse("dashboard:courier_feed")).json()["orders"][0]["step"], "deliver")
        res = post(self.client, act, {"action": "delivered", "order": order.pk, "tip": "3000", "code": order.delivery_code}).json()
        self.assertEqual(res["orders"], [])
        self.assertEqual(res["report"], {
            "count": 1, "total": 170000.0, "cash": 170000.0, "card": 0.0, "tips": 3000.0, "fees": 10000.0,
            # naqd — kuryerning "kassaga topshiriladigan" hisobida
            "cashDue": 170000.0, "cashDueCount": 1,
        })
        self.assertContains(self.client.get(reverse("dashboard:courier_home")), "courierPanel")


class ManagerTests(Stage2Base):
    def test_courier_states_and_assign(self):
        order = place_order(self.data(), self.customer, now=WED_13)
        User.objects.create_user("kur2", password="x", role=User.Role.COURIER, branch=self.branch)  # offline
        self.client.force_login(self.manager)
        res = post(self.client, reverse("dashboard:manager_action"), {"action": "assign", "order": order.pk, "courier": self.courier.pk})
        self.assertEqual(res.status_code, 200)
        states = {c["name"]: c["state"] for c in res.json()["couriers"]}
        self.assertEqual(states, {"kur": "free", "kur2": "offline"})
        order.set_status(Order.Status.ON_THE_WAY)
        feed = self.client.get(reverse("dashboard:manager_feed")).json()
        self.assertEqual({c["name"]: c["state"] for c in feed["couriers"]}["kur"], "busy")

    def test_promo_switches(self):
        url = reverse("dashboard:manager_action")
        # Umumiy (barcha filiallar) almashtirgich — menejerga taqiqlangan
        self.client.force_login(self.manager)
        res = post(self.client, url, {"action": "toggle_2plus1"})
        self.assertEqual(res.status_code, 403)
        self.site.refresh_from_db()
        self.assertFalse(self.site.promo_2plus1_enabled)
        self.assertFalse(self.client.get(reverse("dashboard:manager_feed")).json()["promos"]["canToggle"])
        self.client.force_login(User.objects.create_user("sa", password="x", role=User.Role.SUPER_ADMIN))
        self.assertTrue(post(self.client, url, {"action": "toggle_2plus1"}).json()["promos"]["twoPlusOne"])
        self.assertFalse(post(self.client, url, {"action": "toggle_happy_hours"}).json()["promos"]["happyHours"])
        self.site.refresh_from_db()
        self.assertEqual((self.site.promo_2plus1_enabled, self.site.happy_hours_enabled), (True, False))


class PromoTests(Stage2Base):
    def test_two_plus_one_makes_cheapest_pizza_free(self):
        self.site.promo_2plus1_enabled = True
        self.site.save()
        q = build_quote(self.data(items=self.items(qty=3)), at=WED_13)
        self.assertEqual((q.auto_discount_kind, q.auto_discount), ("2plus1", Decimal("80000")))
        self.assertEqual(build_quote(self.data(items=self.items(qty=2)), at=WED_13).auto_discount, 0)
        q = build_quote(self.data(items=self.items(qty=6)), at=WED_13)
        self.assertEqual(q.auto_discount, Decimal("160000"))

    def test_happy_hours_master_switch(self):
        HappyHour.objects.create(title="Lunch", start_time=time(12), end_time=time(15), discount_percent=20)
        self.assertEqual(build_quote(self.data(), at=WED_13).auto_discount_kind, "happy_hour")
        self.site.happy_hours_enabled = False
        self.site.save()
        self.assertEqual(build_quote(self.data(), at=WED_13).auto_discount, 0)


@override_settings(TELEGRAM_BOT_TOKEN="test-token", TELEGRAM_COURIER_BOT_TOKEN="courier-token",
                   TELEGRAM_ADMIN_CHAT_ID="-100", TELEGRAM_KITCHEN_CHAT_ID="-200")
class TelegramStage2Tests(Stage2Base):
    def test_ready_order_goes_to_courier_with_location(self):
        order = place_order(self.data(), self.customer, now=WED_13)
        order.courier = self.courier
        order.status = Order.Status.READY
        order.save()
        with mock.patch.object(telegram, "send_message") as send, mock.patch.object(telegram, "call") as call:
            telegram._send_status_change(order.pk)
        chats = [c.args[0] for c in send.call_args_list]
        self.assertIn(555, chats)
        self.assertIn("tayyor", send.call_args_list[chats.index(555)].args[1])
        self.assertEqual(send.call_args_list[chats.index(555)].kwargs["bot"], "courier")  # kuryer boti orqali
        call.assert_any_call("sendLocation", {"chat_id": 555, "latitude": 41.32, "longitude": 69.25}, bot="courier")

    def test_new_order_also_goes_to_kitchen_group(self):
        order = place_order(self.data(), self.customer, now=WED_13)
        with mock.patch.object(telegram, "send_message", return_value={"result": {"message_id": 1}}) as send:
            telegram._send_new_order(order.pk)
        self.assertIn("-200", [c.args[0] for c in send.call_args_list])

    def test_progress_bar_has_ready_step(self):
        order = Order.objects.create(customer_name="A", phone="+998901112233", total=1, status=Order.Status.READY)
        self.assertIn("📦 <b>Tayyor</b>", telegram.progress_bar(order))


class EventRequestTests(Stage2Base):
    def setUp(self):
        super().setUp()
        self.event = Event.objects.create(title="Free coffee for 3 pizza", slug="coffee", image="events/x.webp")

    def test_request_saved_and_sent_to_admin_group(self):
        url = reverse("core:event_request")
        self.assertEqual(post(self.client, url, {"event": self.event.pk, "name": "", "phone": "1"}).status_code, 400)
        with mock.patch.object(telegram, "notify_staff") as notify:
            res = post(self.client, url, {"event": self.event.pk, "name": "Ali", "phone": "90 123 45 67", "people": 3})
        self.assertEqual(res.status_code, 201)
        req = EventRequest.objects.get()
        self.assertEqual((req.phone, req.people), ("+998901234567", 3))
        self.assertIn("Free coffee", notify.call_args[0][0])
        self.event.accepts_requests = False
        self.event.save()
        self.assertEqual(post(self.client, url, {"event": self.event.pk, "name": "Ali", "phone": "901234567"}).status_code, 404)

    def test_home_has_new_design_elements(self):
        self.product.is_popular = True
        self.product.save()
        res = self.client.get(reverse("core:home"))
        for marker in ("neon-bolt", "flame-banner", "setRate(r)", "pip()", "eventModal", "scroll-top", 'data-form="1"'):
            self.assertContains(res, marker)

"""Menejer paneli: chap menyuli bosh sahifa, cheklangan menyu, filial izolyatsiyasi, ichki sahifalar va stop-list."""
from datetime import timedelta

from django.urls import reverse
from django.utils import timezone

from apps.branches.tests import BranchBase
from apps.catalog.inventory import refresh_availability
from apps.catalog.models import BranchProductStop, Ingredient, IngredientStock, RecipeItem
from apps.orders.services import CheckoutError, place_order
from apps.orders.tests import WED_13

from .manager_views import MANAGER_MENU


class ManagerPanelTests(BranchBase):
    def test_login_redirects_to_manager_home_with_sidebar(self):
        self.client.force_login(self.manager)
        res = self.client.get(reverse("dashboard:manager_home"))
        self.assertEqual(res.status_code, 200)
        html = res.content.decode()
        self.assertIn('class="mgr-sidebar"', html)
        self.assertIn("theme-switch", html)
        self.assertIn(reverse("accounts:staff_logout"), html)
        self.assertIn('id="mgr-chart"', html)

    def test_menu_is_limited_and_every_item_opens(self):
        self.client.force_login(self.manager)
        html = self.client.get(reverse("dashboard:manager_home")).content.decode()
        for name, _icon, _label in MANAGER_MENU:
            url = reverse(name)
            with self.subTest(item=name):
                self.assertIn(f'href="{url}"', html)
                self.assertEqual(self.client.get(url).status_code, 200, url)
        # Super Admin bo'limlari menejer menyusida yo'q va ochilmaydi
        for name in ("dashboard:branches", "dashboard:audit", "dashboard:admin_products", "admin:index"):
            with self.subTest(forbidden=name):
                self.assertNotIn(f'href="{reverse(name)}"', html)
        for name in ("dashboard:branches", "dashboard:audit", "dashboard:admin_products"):
            self.assertNotEqual(self.client.get(reverse(name)).status_code, 200)

    def test_inner_pages_keep_sidebar(self):
        self.client.force_login(self.manager)
        home = reverse("dashboard:manager_home")
        for name, _icon, _label in MANAGER_MENU[1:]:
            url = reverse(name)
            with self.subTest(page=name):
                html = self.client.get(url).content.decode()
                if name == "dashboard:kitchen":  # to'liq ekranli KDS — "← Bosh panelga" bilan
                    self.assertIn(f'href="{home}" class="btn-back"', html)
                    continue
                self.assertIn('class="mgr-sidebar"', html)
                self.assertIn(f'href="{url}" class="mgr-link is-active"', html)
                self.assertNotIn(f'href="{reverse("dashboard:promotions")}" class="category-tab', html)  # eski menyu yo'q

    def test_waiter_gets_shell_with_own_home_only(self):
        from apps.orders.tests import User

        waiter = User.objects.create_user("ofitsiant", password="x", role=User.Role.WAITER, branch=self.branch)
        self.client.force_login(waiter)
        html = self.client.get(reverse("dashboard:staff_home")).content.decode()
        self.assertIn('class="mgr-sidebar"', html)
        self.assertNotIn(f'href="{reverse("dashboard:finance")}"', html)

    def test_dashboard_shows_only_own_branch(self):
        order = place_order(self.data(), self.customer, now=WED_13)
        self.assertEqual(order.branch, self.branch)
        self.client.force_login(self.manager)
        recent = self.client.get(reverse("dashboard:manager_home")).context["d"]["recent"]
        self.assertIn(order.pk, [o["id"] for o in recent])
        self.client.force_login(self.far_manager)
        recent = self.client.get(reverse("dashboard:manager_home")).context["d"]["recent"]
        self.assertNotIn(order.pk, [o["id"] for o in recent])

    def test_live_map_moved(self):
        self.client.force_login(self.manager)
        self.assertContains(self.client.get(reverse("dashboard:live_map")), "manager-data")


class BranchStopListTests(BranchBase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.manager)
        self.url = reverse("dashboard:branch_menu")

    def test_manager_stops_and_returns_dish_in_own_branch_only(self):
        self.client.post(self.url, {"id": self.product.pk, "action": "stop"})
        stop = BranchProductStop.objects.get(product=self.product)
        self.assertEqual(stop.branch, self.branch)
        self.assertTrue(stop.manual)
        self.assertFalse(BranchProductStop.objects.filter(branch=self.far_branch).exists())
        # shu filialda buyurtma berib bo'lmaydi (sabab — masalliq emas, umumiy matn)
        with self.assertRaises(CheckoutError) as err:
            place_order(self.data(), self.customer, now=WED_13)
        self.assertIn("items", err.exception.args[0])
        self.client.post(self.url, {"id": self.product.pk, "action": "resume"})
        self.assertFalse(BranchProductStop.objects.exists())

    def test_restock_does_not_return_manual_stop(self):
        ing = Ingredient.objects.create(name="Un")
        RecipeItem.objects.create(product=self.product, ingredient=ing, quantity=100)
        IngredientStock.objects.create(branch=self.branch, ingredient=ing, stock=1000)
        self.client.post(self.url, {"id": self.product.pk, "action": "stop"})
        refresh_availability(self.branch.pk)
        self.assertTrue(BranchProductStop.objects.filter(branch=self.branch, product=self.product, manual=True).exists())

    def test_auto_stop_cannot_be_returned_by_hand(self):
        BranchProductStop.objects.create(branch=self.branch, product=self.product, manual=False)
        self.client.post(self.url, {"id": self.product.pk, "action": "resume"})
        self.assertTrue(BranchProductStop.objects.filter(product=self.product).exists())

    def test_page_lists_dishes_with_state(self):
        res = self.client.get(self.url)
        self.assertContains(res, "Pepperoni")
        self.assertContains(res, 'value="stop"')

    def test_stop_with_reason_and_end_of_day(self):
        self.client.post(self.url, {"id": self.product.pk, "action": "stop", "reason": "Pech buzilgan", "duration": "day"})
        stop = BranchProductStop.objects.get(product=self.product)
        self.assertEqual(stop.reason, "Pech buzilgan")
        self.assertEqual(stop.created_by, self.manager)
        self.assertIsNotNone(stop.until)
        self.assertGreater(stop.until, timezone.now())
        self.assertContains(self.client.get(self.url), "Pech buzilgan")

    def test_expired_stop_no_longer_blocks_orders(self):
        BranchProductStop.objects.create(branch=self.branch, product=self.product, manual=True,
                                         until=timezone.now() - timedelta(minutes=1))
        order = place_order(self.data(), self.customer, now=WED_13)  # muddati o'tgan — to'sqinlik qilmaydi
        self.assertEqual(order.branch, self.branch)
        self.client.get(self.url)  # sahifa ochilganda tozalanadi
        self.assertFalse(BranchProductStop.objects.exists())

    def test_checkout_config_has_active_branch_stops(self):
        from apps.orders.services import checkout_config

        BranchProductStop.objects.create(branch=self.branch, product=self.product, manual=True)
        BranchProductStop.objects.create(branch=self.far_branch, product=self.product, manual=True,
                                         until=timezone.now() - timedelta(minutes=1))
        stops = checkout_config()["branchStops"]
        self.assertEqual(stops, {str(self.branch.pk): [self.product.pk]})

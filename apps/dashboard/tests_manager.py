"""Menejer paneli: chap menyuli bosh sahifa, cheklangan menyu, filial izolyatsiyasi, ichki sahifalar va stop-list."""
from django.urls import reverse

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

    def test_inner_pages_have_back_button_to_manager_home(self):
        self.client.force_login(self.manager)
        home = reverse("dashboard:manager_home")
        for name, _icon, _label in MANAGER_MENU[1:]:
            with self.subTest(page=name):
                html = self.client.get(reverse(name)).content.decode()
                self.assertIn(f'href="{home}" class="btn-back"', html)
                # eski gorizontal menyu (bo'limlar tugmalari qatori) yo'q
                self.assertNotIn(f'href="{reverse("dashboard:promotions")}" class="category-tab', html)
                self.assertNotIn(f'href="{reverse("accounts:password_change")}" class="category-tab', html)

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

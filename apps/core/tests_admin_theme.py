"""Django admin'ning PizzaShop ko'rinishi: bosh panel (dashboard), yon menyu va har bir bo'lim sahifasi ochiladi."""
from django.contrib import admin
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import NoReverseMatch, reverse

from apps.core.templatetags.admin_theme import ICONS, MODEL_ICONS


class AdminThemeTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.boss = get_user_model().objects.create_superuser(username="boss", password="Very-Strong-Pass-1")

    def setUp(self):
        self.client.force_login(self.boss)

    def test_dashboard_renders_kpis_sidebar_and_sections(self):
        res = self.client.get(reverse("admin:index"))
        self.assertEqual(res.status_code, 200)
        for marker in ('id="pz-sidebar"', 'class="pz-kpis"', 'id="pz-chart-data"', "css/admin.css", "js/admin.js"):
            self.assertContains(res, marker)
        self.assertContains(res, reverse("admin:orders_order_changelist"))

    def test_every_model_page_opens_with_new_layout(self):
        for model in admin.site._registry:
            meta = model._meta
            for name in ("changelist", "add"):
                try:
                    url = reverse(f"admin:{meta.app_label}_{meta.model_name}_{name}")
                except NoReverseMatch:
                    continue
                with self.subTest(url=url):
                    res = self.client.get(url)
                    self.assertIn(res.status_code, (200, 302, 403), url)
                    if res.status_code == 200:
                        self.assertContains(res, 'id="pz-sidebar"')

    def test_login_page_is_styled_and_has_no_sidebar(self):
        self.client.logout()
        res = self.client.get(reverse("admin:login"))
        self.assertContains(res, "css/admin.css")
        self.assertNotContains(res, 'id="pz-sidebar"')

    def test_old_dashboard_home_redirects_to_admin(self):
        res = self.client.get("/dashboard/admin/")
        self.assertRedirects(res, reverse("admin:index"), fetch_redirect_response=False)

    def test_sidebar_has_every_old_panel_and_each_opens(self):
        from apps.core.templatetags.admin_theme import PANEL_GROUPS

        html = self.client.get(reverse("admin:index")).content.decode()
        for _title, items in PANEL_GROUPS:
            for name, _icon, _label in items:
                url = reverse(name)
                with self.subTest(panel=name):
                    self.assertIn(f'href="{url}"', html)
                    self.assertEqual(self.client.get(url).status_code, 200, url)

    def test_inner_pages_keep_full_sidebar(self):
        """Har bir ichki bo'limda chap menyu doim turadi: bosh panel, barcha bo'limlar, joriy band ajratilgan."""
        from apps.core.templatetags.admin_theme import PANEL_GROUPS

        urls = [reverse(name) for _t, items in PANEL_GROUPS for name, _i, _l in items]
        for url in urls:
            if url == reverse("dashboard:kitchen"):
                continue  # oshxona ekrani — to'liq ekranli KDS, alohida (pastdagi test)
            with self.subTest(page=url):
                html = self.client.get(url).content.decode()
                self.assertIn('class="mgr-sidebar"', html)
                self.assertIn(f'href="{reverse("admin:index")}" class="mgr-link', html)
                for other in urls:
                    self.assertIn(f'href="{other}"', html)
                self.assertIn(f'href="{url}" class="mgr-link is-active" aria-current="page"', html)
                self.assertIn("theme-switch", html)
                self.assertIn(reverse("accounts:staff_logout"), html)

    def test_kitchen_screen_has_back_to_admin(self):
        html = self.client.get(reverse("dashboard:kitchen")).content.decode()
        self.assertIn(f'href="{reverse("admin:index")}" class="btn-back"', html)

    def test_manager_sidebar_is_limited(self):
        from apps.accounts.models import User
        from apps.branches.models import Branch

        branch = Branch.objects.create(name="Test filial", latitude=41.31, longitude=69.27)
        manager = User.objects.create_user("mgr_nav", password="x", role=User.Role.MANAGER, branch=branch)
        self.client.force_login(manager)
        html = self.client.get(reverse("dashboard:couriers")).content.decode()
        self.assertIn(f'href="{reverse("dashboard:manager_home")}" class="mgr-link', html)
        for forbidden in ("admin:index", "dashboard:branches", "dashboard:audit", "dashboard:admin_products"):
            self.assertNotIn(f'href="{reverse(forbidden)}"', html)

    def test_sidebar_labels_in_uzbek(self):
        from django.utils import translation

        with translation.override("uz"):
            html = self.client.get(reverse("admin:index"), HTTP_ACCEPT_LANGUAGE="uz").content.decode()
        for label in ("Analitika", "Buyurtmalar doskasi", "Aksiyalar", "Oshxona ekrani", "Ombor", "Jonli xarita", "Kuryerlar",
                      "Xodimlar", "Moliya", "Filiallar", "Audit jurnali", "Menyu va narxlar", "Yetkazish zonalari",
                      "Top-100 mijozlar", "Sharhlar"):
            with self.subTest(label=label):
                self.assertIn(label, html)

    def test_icons_exist_for_mapped_models(self):
        self.assertFalse({v for v in MODEL_ICONS.values()} - set(ICONS))
        from apps.core.templatetags.admin_theme import PANEL_GROUPS

        self.assertFalse({icon for _t, items in PANEL_GROUPS for _n, icon, _l in items} - set(ICONS))

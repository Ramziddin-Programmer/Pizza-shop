"""
2-bosqich testlari: universal login, rollar (RBAC), Smart Redirect, Audit Log, django-axes, i18n.

    python manage.py test apps
"""
import json
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import translation

from apps.audit.models import AuditLog
from apps.catalog.models import Category, Product, ProductSize
from apps.orders.models import Order

User = get_user_model()
PASSWORD = "Pizza-Secret-2026"


def make_user(username, role=User.Role.CUSTOMER, **extra):
    return User.objects.create_user(username=username, password=PASSWORD, role=role, **extra)


class AuthTestCase(TestCase):
    def setUp(self):
        super().setUp()
        translation.activate("uz")  # oldingi testdagi faol til reverse() ga o'tib qolmasin

    def post_json(self, name, payload):
        return self.client.post(reverse(name), json.dumps(payload), content_type="application/json")

    def login(self, identifier, password=PASSWORD, **extra):
        return self.post_json("accounts:login", {"identifier": identifier, "password": password, **extra})


class LoginTests(AuthTestCase):
    def setUp(self):
        super().setUp()
        self.user = make_user("aziz", email="aziz@mail.uz", phone="+998901234567", first_name="Aziz")

    def test_login_with_username_email_or_phone(self):
        for identifier in ("aziz", "AZIZ", "aziz@mail.uz", "Aziz@Mail.uz", "+998901234567", "90 123 45 67", "998901234567"):
            with self.subTest(identifier=identifier):
                res = self.login(identifier)
                self.assertEqual(res.status_code, 200, res.content)
                self.assertEqual(res.json()["user"]["role"], "customer")
                self.client.logout()

    def test_wrong_password_and_empty_fields(self):
        res = self.login("aziz", "wrong")
        self.assertEqual(res.status_code, 400)
        self.assertIn("form", res.json()["errors"])
        res = self.post_json("accounts:login", {"identifier": "", "password": ""})
        self.assertEqual(set(res.json()["errors"]), {"identifier", "password"})

    def test_remember_me(self):
        self.login("aziz", remember=False)
        self.assertTrue(self.client.session.get_expire_at_browser_close())
        self.client.logout()
        self.login("aziz", remember=True)
        self.assertFalse(self.client.session.get_expire_at_browser_close())

    def test_inactive_user_cannot_log_in(self):
        self.user.is_active = False
        self.user.save()
        self.assertEqual(self.login("aziz").status_code, 400)

    def test_response_has_no_secrets(self):
        payload = self.login("aziz").json()["user"]
        self.assertEqual(set(payload), {"name", "initials", "login", "role", "bonus", "phone", "phoneVerified", "isStaff"})


class SmartRedirectTests(AuthTestCase):
    def test_redirect_by_role(self):
        cases = {
            User.Role.SUPER_ADMIN: reverse("admin:index"),  # maxfiy manzil (settings.ADMIN_URL)
            User.Role.MANAGER: "/dashboard/manager/",
            User.Role.COURIER: "/dashboard/courier/",
            User.Role.CUSTOMER: None,  # mijoz turgan sahifasida (asosiy saytda) qoladi
        }
        for role, expected in cases.items():
            with self.subTest(role=role):
                make_user(f"user_{role}", role=role)
                res = self.login(f"user_{role}")
                self.assertEqual(res.json()["redirect"], expected)
                self.client.logout()

    def test_next_is_used_only_when_safe(self):
        make_user("manager", role=User.Role.MANAGER)
        self.assertEqual(self.login("manager", next="/dashboard/orders/").json()["redirect"], "/dashboard/orders/")
        self.client.logout()
        self.assertEqual(self.login("manager", next="https://evil.example/").json()["redirect"], "/dashboard/manager/")


class RoleFlagsTests(TestCase):
    def test_only_super_admin_gets_admin_access(self):
        admin = make_user("boss", role=User.Role.SUPER_ADMIN)
        manager = make_user("op", role=User.Role.MANAGER)
        self.assertTrue(admin.is_staff and admin.is_superuser)
        self.assertFalse(manager.is_staff or manager.is_superuser)
        manager.role = User.Role.SUPER_ADMIN
        manager.save()
        self.assertTrue(manager.is_staff)
        admin.role = User.Role.MANAGER  # roli tushirilsa, admin huquqi ham olinadi
        admin.save()
        self.assertFalse(admin.is_staff or admin.is_superuser)

    def test_createsuperuser_is_super_admin(self):
        user = User.objects.create_superuser("root", password=PASSWORD, email="root@pizzashop.uz")
        self.assertEqual(user.role, User.Role.SUPER_ADMIN)

    def test_username_is_generated_and_empty_contacts_are_null(self):
        a = User.objects.create_user(email="Ali@Mail.uz", password=PASSWORD)
        b = User.objects.create_user(email="ali@gmail.com", password=PASSWORD)
        c = User.objects.create_user(phone="+998901112233", password=PASSWORD)
        self.assertEqual((a.username, a.email), ("ali", "ali@mail.uz"))
        self.assertEqual(b.username, "ali2")
        self.assertEqual(c.username, "u901112233")
        self.assertIsNone(c.email)  # bir nechta foydalanuvchida email bo'sh bo'lishi mumkin
        User.objects.create_user(phone="+998901112244", password=PASSWORD)


class PermissionTests(AuthTestCase):
    def test_anonymous_is_sent_to_login_modal_with_next(self):
        res = self.client.get(reverse("dashboard:orders"))
        self.assertEqual(res.status_code, 302)
        self.assertEqual(res["Location"], "/?next=/dashboard/orders/#login")

    def test_panels_check_role_on_the_server(self):
        matrix = {
            # Rollarning bosh sahifalari: faqat o'z roli kiradi (kuryer admin sahifasiga kira olmaydi)
            "dashboard:admin_analytics": {User.Role.SUPER_ADMIN: 200, User.Role.MANAGER: 403, User.Role.COURIER: 403, User.Role.CUSTOMER: 403},
            # Menejer paneli (kuryerlar holati) — Super Admin ham kuzatadi
            "dashboard:manager_home": {User.Role.MANAGER: 200, User.Role.SUPER_ADMIN: 200, User.Role.COURIER: 403, User.Role.COOK: 403, User.Role.CUSTOMER: 403},
            "dashboard:kitchen": {User.Role.COOK: 200, User.Role.MANAGER: 200, User.Role.SUPER_ADMIN: 200, User.Role.COURIER: 403, User.Role.CUSTOMER: 403},
            "dashboard:courier_home": {User.Role.COURIER: 200, User.Role.SUPER_ADMIN: 403, User.Role.MANAGER: 403, User.Role.CUSTOMER: 403},
            "dashboard:orders": {User.Role.MANAGER: 200, User.Role.SUPER_ADMIN: 200, User.Role.COURIER: 403, User.Role.CUSTOMER: 403},
            "dashboard:courier": {User.Role.COURIER: 200, User.Role.MANAGER: 403, User.Role.CUSTOMER: 403},
            # Xodimlar mijoz kabinetiga kirmaydi — o'z paneliga yo'naltiriladi (qat'iy rollar ajratish)
            "accounts:profile": {User.Role.CUSTOMER: 200, User.Role.COURIER: 302},
        }
        for role in User.Role.values:
            make_user(f"u_{role}", role=role)
        for url_name, expected in matrix.items():
            for role, status in expected.items():
                with self.subTest(url=url_name, role=role):
                    self.client.force_login(User.objects.get(username=f"u_{role}"))
                    self.assertEqual(self.client.get(reverse(url_name)).status_code, status)

    def test_anonymous_cannot_open_role_pages(self):
        for url in ("/dashboard/admin/", "/dashboard/manager/", "/dashboard/courier/", "/profile/"):
            with self.subTest(url=url):
                res = self.client.get(url)
                self.assertEqual(res.status_code, 302)
                self.assertEqual(res["Location"], f"/?next={url}#login")

    def test_role_page_greets_and_has_logout(self):
        cases = {User.Role.SUPER_ADMIN: "/dashboard/admin/analytics/", User.Role.MANAGER: "/dashboard/manager/", User.Role.COURIER: "/dashboard/courier/"}
        for role, url in cases.items():
            with self.subTest(role=role), translation.override("en"):
                self.client.force_login(make_user(f"g_{role}", role=role))
                html = self.client.get(f"/en{url}").content.decode()
                self.assertIn(f"Welcome, {User.Role(role).label}!", html)
                self.assertTrue("$store.auth.logout()" in html or reverse("accounts:staff_logout") in html)

    def test_old_account_url_redirects_to_profile(self):
        res = self.client.get("/account/")
        self.assertEqual((res.status_code, res["Location"]), (302, "/profile/"))

    def test_manager_cannot_open_django_admin(self):
        self.client.force_login(make_user("op", role=User.Role.MANAGER))
        self.assertEqual(self.client.get(reverse("admin:index")).status_code, 302)  # admin login sahifasiga


class SignupTests(AuthTestCase):
    def signup(self, **data):
        payload = {"name": "Malika", "email": "malika@mail.uz", "phone": "", "password": PASSWORD, **data}
        return self.post_json("accounts:signup", payload)

    def test_signup_creates_customer_and_logs_in(self):
        res = self.signup(phone="90 765 43 21")
        self.assertEqual(res.status_code, 201, res.content)
        user = User.objects.get(email="malika@mail.uz")
        self.assertEqual((user.role, user.phone, user.username, user.first_name), ("customer", "+998907654321", "malika", "Malika"))
        self.assertEqual(int(self.client.session["_auth_user_id"]), user.pk)

    def test_signup_validation(self):
        make_user("x", email="taken@mail.uz", phone="+998900000001")
        cases = [
            ({"name": "M"}, "name"),
            ({"email": "not-an-email"}, "email"),
            ({"email": "TAKEN@mail.uz"}, "email"),
            ({"phone": "12345"}, "phone"),
            ({"phone": "+998 90 000 00 01"}, "phone"),
            ({"password": "12345678"}, "password"),  # faqat raqam / oddiy parol
        ]
        for data, field in cases:
            with self.subTest(data=data):
                res = self.signup(**data)
                self.assertEqual(res.status_code, 400)
                self.assertIn(field, res.json()["errors"])
        self.assertFalse(User.objects.filter(email="malika@mail.uz").exists())


class PasswordResetTests(AuthTestCase):
    def test_same_answer_for_known_and_unknown_email(self):
        make_user("aziz", email="aziz@mail.uz")
        known = self.post_json("accounts:password_reset", {"email": "aziz@mail.uz"})
        unknown = self.post_json("accounts:password_reset", {"email": "nobody@mail.uz"})
        self.assertEqual((known.status_code, known.json()), (unknown.status_code, unknown.json()))
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("/auth/reset/", mail.outbox[0].body)

    def test_reset_link_page_and_new_password(self):
        make_user("aziz", email="aziz@mail.uz")
        self.post_json("accounts:password_reset", {"email": "aziz@mail.uz"})
        link = next(line for line in mail.outbox[0].body.splitlines() if "/auth/reset/" in line)
        path = link.split("testserver", 1)[1]
        res = self.client.get(path, follow=True)  # Django tokenni sessiyaga olib, set-password ga yo'naltiradi
        self.assertContains(res, 'name="new_password1"')
        res = self.client.post(res.redirect_chain[-1][0], {"new_password1": "Brand-New-Pass-77", "new_password2": "Brand-New-Pass-77"})
        self.assertEqual(res.status_code, 302)
        self.assertEqual(self.login("aziz", "Brand-New-Pass-77").status_code, 200)


@override_settings(AXES_FAILURE_LIMIT=3)
class LockoutTests(AuthTestCase):
    def test_too_many_failed_attempts_are_blocked(self):
        make_user("aziz")
        for _ in range(3):
            self.login("aziz", "wrong")
        res = self.login("aziz")  # to'g'ri parol bilan ham — blok
        self.assertEqual(res.status_code, 429)
        self.assertIn("form", res.json()["errors"])

    def post_from(self, ip, password, **headers):
        return self.client.post(
            reverse("accounts:login"), json.dumps({"identifier": "aziz", "password": password}),
            content_type="application/json", REMOTE_ADDR=ip, **headers,
        )

    def test_attacker_cannot_lock_out_the_real_user(self):
        """Begona IP dan xato parollar xodimni emas, faqat hujumchining o'zini bloklaydi."""
        make_user("aziz")
        for _ in range(3):
            self.post_from("5.5.5.5", "wrong")
        self.assertEqual(self.post_from("5.5.5.5", PASSWORD).status_code, 429)
        self.assertEqual(self.post_from("9.9.9.9", PASSWORD).status_code, 200)

    def test_spoofed_forwarded_for_does_not_bypass_lockout(self):
        """X-Forwarded-For ni har safar o'zgartirib, blokni chetlab o'tib bo'lmaydi."""
        make_user("aziz")
        for i in range(3):
            self.post_from("5.5.5.5", "wrong", HTTP_X_FORWARDED_FOR=f"10.0.0.{i}")
        res = self.post_from("5.5.5.5", PASSWORD, HTTP_X_FORWARDED_FOR="10.0.0.99")
        self.assertEqual(res.status_code, 429)

    @override_settings(CLIENT_IP_HEADER="HTTP_CF_CONNECTING_IP")
    def test_cloudflare_header_is_used_when_configured(self):
        make_user("aziz")
        for _ in range(3):
            self.post_from("127.0.0.1", "wrong", HTTP_CF_CONNECTING_IP="5.5.5.5")
        # Tunnel orqali hamma 127.0.0.1 — lekin haqiqiy mijoz boshqa IP: bloklanmaydi
        self.assertEqual(self.post_from("127.0.0.1", PASSWORD, HTTP_CF_CONNECTING_IP="9.9.9.9").status_code, 200)


class AuditTests(AuthTestCase):
    def test_staff_login_and_failed_login_are_logged(self):
        make_user("op", role=User.Role.MANAGER)
        make_user("aziz")
        self.login("op")
        self.client.logout()
        self.login("aziz")  # mijoz kirishi yozilmaydi
        self.login("ghost", "x")
        actions = list(AuditLog.objects.order_by("created_at").values_list("action", "actor_role", "object_repr"))
        self.assertIn(("login", "manager", str(User.objects.get(username="op"))), actions)
        self.assertIn(("logout", "manager", str(User.objects.get(username="op"))), actions)
        self.assertIn(("login_failed", "", "ghost"), actions)
        self.assertFalse(AuditLog.objects.filter(actor__username="aziz").exists())

    def test_price_change_in_admin_is_logged_with_diff(self):
        admin = make_user("boss", role=User.Role.SUPER_ADMIN)
        cat = Category.objects.create(slug="meat", name_uz="Go'shtli", name_en="Meat")
        product = Product.objects.create(slug="italian", name_uz="Italyan", name_en="Italian", category=cat, image="products/x.webp")
        size = ProductSize.objects.create(product=product, size_cm=28, price=Decimal("79000"), is_default=True)
        self.client.force_login(admin)
        url = reverse("admin:catalog_product_change", args=[product.pk])
        data = {
            "category": cat.pk, "name_uz": "Italyan", "name_ru": "", "name_en": "Italian",
            "slug": "italian", "description_uz": "", "description_ru": "", "description_en": "",
            "is_active": "on", "is_available": "on", "sort_order": 0,
            "sizes-TOTAL_FORMS": 1, "sizes-INITIAL_FORMS": 1, "sizes-MIN_NUM_FORMS": 0, "sizes-MAX_NUM_FORMS": 1000,
            "sizes-0-id": size.pk, "sizes-0-product": product.pk, "sizes-0-size_cm": 28,
            "sizes-0-label_uz": "", "sizes-0-label_ru": "", "sizes-0-label_en": "",
            "sizes-0-price": "85000", "sizes-0-weight_g": "", "sizes-0-is_default": "on",
            "recipe-TOTAL_FORMS": 0, "recipe-INITIAL_FORMS": 0, "recipe-MIN_NUM_FORMS": 0, "recipe-MAX_NUM_FORMS": 1000,
            "allow_half": "on",
            "combo_items-TOTAL_FORMS": 0, "combo_items-INITIAL_FORMS": 0, "combo_items-MIN_NUM_FORMS": 0, "combo_items-MAX_NUM_FORMS": 1000,
        }
        res = self.client.post(url, data)
        self.assertEqual(res.status_code, 302, res.content.decode()[:2000])
        log = AuditLog.objects.get(action="update", object_type="catalog.productsize")
        self.assertEqual(log.changes, {"price": ["79000", "85000"]})
        self.assertEqual(log.actor, admin)

    def test_order_cancel_by_manager_is_logged(self):
        manager = make_user("op", role=User.Role.MANAGER)
        order = Order.objects.create(customer_name="Aziz", phone="+998901234567")
        order.set_status(Order.Status.CANCELLED, changed_by=manager, note="Mijoz so'radi")
        log = AuditLog.objects.get(action="cancel")
        self.assertEqual((log.actor, log.object_id, log.note), (manager, str(order.pk), "Mijoz so'radi"))

    def test_audit_log_is_append_only(self):
        log = AuditLog.objects.create(action="login")
        with self.assertRaises(PermissionError):
            log.save()
        with self.assertRaises(PermissionError):
            log.delete()
        with self.assertRaises(PermissionError):
            AuditLog.objects.all().delete()
        self.client.force_login(make_user("boss", role=User.Role.SUPER_ADMIN))
        res = self.client.get(reverse("admin:audit_auditlog_change", args=[log.pk]))
        self.assertEqual(res.status_code, 200)  # ko'rish mumkin
        self.assertNotContains(res, 'name="_save"')  # saqlash tugmasi yo'q


class I18nTests(TestCase):
    def setUp(self):
        cat = Category.objects.create(slug="meat", name_uz="Go'shtli", name_ru="Мясные", name_en="Meat")
        p = Product.objects.create(slug="italian", name_uz="Italyan", name_ru="Итальянская", name_en="Italian", category=cat, image="products/x.webp")
        ProductSize.objects.create(product=p, size_cm=28, price=Decimal("79000"), is_default=True)

    def test_each_language_has_its_own_url_and_texts(self):
        cases = {"/": ("uz", "Menyu", "Italyan"), "/ru/": ("ru", "Меню", "Итальянская"), "/en/": ("en", "Menu", "Italian")}
        for url, (lang, menu, name) in cases.items():
            with self.subTest(url=url):
                res = self.client.get(url)
                self.assertContains(res, f'<html lang="{lang}">')
                self.assertContains(res, menu)
                self.assertContains(res, name)
                self.assertContains(res, 'hreflang="ru"')

    def test_language_switcher_links_point_to_same_page(self):
        res = self.client.get("/ru/")
        self.assertContains(res, 'href="/" hreflang="uz"')
        self.assertContains(res, 'href="/en/" hreflang="en"')

    def test_missing_translation_falls_back_to_uzbek(self):
        Category.objects.filter(slug="meat").update(name_en=None)
        self.assertContains(self.client.get("/en/"), "Go&#x27;shtli")

    def test_user_language_follows_the_site(self):
        user = make_user("aziz")
        self.client.force_login(user)
        self.client.get("/ru/")
        user.refresh_from_db()
        self.assertEqual(user.language, "ru")

    def test_js_catalog(self):
        res = self.client.get("/ru/jsi18n/")
        # Katalog JSON'da ruscha matn ekranlangan holda keladi — json.dumps bilan bir xil
        self.assertContains(res, json.dumps("Hi, %s!") + ": " + json.dumps("Здравствуйте, %s!"))
        self.assertNotContains(res, "abbrev. month")  # admin matnlari katalogga kirmaydi

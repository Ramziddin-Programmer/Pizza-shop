"""Xavfsizlik: admin manzili, login urinishlari limiti (admin ham), xato sahifalari, robots.txt."""
from django.conf import settings
from django.template.loader import get_template
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.accounts.models import User


class SecurityTests(TestCase):
    def test_admin_not_on_default_url(self):
        self.assertNotEqual(settings.ADMIN_URL, "admin/")
        self.assertEqual(reverse("admin:index"), "/" + settings.ADMIN_URL)
        self.assertEqual(self.client.get("/admin/").status_code, 404)

    def test_admin_login_is_rate_limited(self):
        User.objects.create_user("boss", password="Corr3ct-pass!", role=User.Role.SUPER_ADMIN, is_staff=True, is_superuser=True)
        url = reverse("admin:login")
        for _ in range(5):
            self.client.post(url, {"username": "boss", "password": "bad"})
        # Blokdan keyin to'g'ri parol ham o'tmaydi (aks holda parolni taxmin qilish davom etaverardi)
        res = self.client.post(url, {"username": "boss", "password": "Corr3ct-pass!"})
        self.assertEqual(res.status_code, 429)
        self.assertNotIn("_auth_user_id", self.client.session)

    @override_settings(DEBUG=False)
    def test_custom_404_hides_url_list(self):
        res = self.client.get("/abc-yoq-sahifa/")
        self.assertEqual(res.status_code, 404)
        self.assertTemplateUsed(res, "404.html")
        self.assertNotContains(res, "dashboard/finance", status_code=404)
        self.assertNotContains(res, "URLconf", status_code=404)

    def test_500_template_needs_no_context(self):
        html = get_template("500.html").render()
        self.assertIn("500", html)

    def test_robots_does_not_reveal_admin(self):
        body = self.client.get("/robots.txt").content.decode()
        self.assertNotIn(settings.ADMIN_URL, body)
        self.assertNotIn("/admin/", body)

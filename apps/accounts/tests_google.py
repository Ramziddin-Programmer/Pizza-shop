"""'Google bilan kirish': token tekshiruvi, yangi mijoz, mavjud hisobga ulash, xodimlarni rad etish."""
import json
from unittest import mock

from django.test import TestCase, override_settings
from django.urls import reverse

from .google_auth import GoogleAuthError, verify_credential
from .models import User

INFO = {"iss": "https://accounts.google.com", "sub": "1234567890", "email": "Ali@Gmail.com", "email_verified": True,
        "given_name": "Ali", "family_name": "Valiyev"}


@override_settings(GOOGLE_CLIENT_ID="test-client.apps.googleusercontent.com")
class GoogleLoginTests(TestCase):
    url = reverse("accounts:google_login")

    def login(self, info=INFO):
        with mock.patch("google.oauth2.id_token.verify_oauth2_token", return_value=dict(info)) as verify:
            res = self.client.post(self.url, json.dumps({"credential": "jwt"}), content_type="application/json")
        return res, verify

    def test_new_customer_created_without_password(self):
        res, verify = self.login()
        self.assertEqual(res.status_code, 200, res.content)
        # Token aynan bizning Client ID uchun tekshirildi
        self.assertEqual(verify.call_args.args[2], "test-client.apps.googleusercontent.com")
        user = User.objects.get(google_sub="1234567890")
        self.assertEqual((user.email, user.first_name, user.role), ("ali@gmail.com", "Ali", User.Role.CUSTOMER))
        self.assertFalse(user.has_usable_password())
        self.assertEqual(int(self.client.session["_auth_user_id"]), user.pk)
        # Ikkinchi marta — o'sha profil
        self.client.logout()
        self.login()
        self.assertEqual(User.objects.filter(google_sub="1234567890").count(), 1)

    def test_password_account_with_same_email_not_linked_silently(self):
        """Pre-hijacking: begona odam qurbon emaili bilan parolli profil ochgan — Google unga avtomatik ulanmaydi."""
        existing = User.objects.create_user("ali", email="ali@gmail.com", password="Kuchli-Parol-77")
        res, _ = self.login()
        self.assertEqual(res.status_code, 403)
        self.assertNotIn("_auth_user_id", self.client.session)
        existing.refresh_from_db()
        self.assertIsNone(existing.google_sub)
        self.assertFalse(User.objects.filter(google_sub="1234567890").exists())

    def test_telegram_account_with_same_email_not_linked_silently(self):
        existing = User.objects.create_user("ali", email="ali@gmail.com", telegram_id=555)
        existing.set_unusable_password()
        existing.save()
        res, _ = self.login()
        self.assertEqual(res.status_code, 403)
        existing.refresh_from_db()
        self.assertIsNone(existing.google_sub)

    def test_owner_logged_in_links_google(self):
        existing = User.objects.create_user("ali", email="ali@gmail.com", password="Kuchli-Parol-77")
        self.client.force_login(existing)
        res, _ = self.login()
        self.assertEqual(res.status_code, 200)
        existing.refresh_from_db()
        self.assertEqual(existing.google_sub, "1234567890")
        self.assertTrue(existing.check_password("Kuchli-Parol-77"))

    def test_passwordless_account_with_same_email_linked(self):
        existing = User.objects.create_user("ali", email="ali@gmail.com")
        existing.set_unusable_password()
        existing.save()
        res, _ = self.login()
        self.assertEqual(res.status_code, 200)
        existing.refresh_from_db()
        self.assertEqual(existing.google_sub, "1234567890")

    def test_staff_cannot_use_google(self):
        User.objects.create_user("mgr", email="ali@gmail.com", password="x", role=User.Role.MANAGER)
        res, _ = self.login()
        self.assertEqual(res.status_code, 403)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_unverified_email_rejected(self):
        res, _ = self.login({**INFO, "email_verified": False})
        self.assertEqual(res.status_code, 403)
        self.assertFalse(User.objects.filter(google_sub="1234567890").exists())

    def test_invalid_token_rejected(self):
        with mock.patch("google.oauth2.id_token.verify_oauth2_token", side_effect=ValueError("bad signature")):
            res = self.client.post(self.url, json.dumps({"credential": "forged"}), content_type="application/json")
        self.assertEqual(res.status_code, 403)
        self.assertFalse(User.objects.exists())

    @override_settings(GOOGLE_CLIENT_ID="")
    def test_not_configured(self):
        with self.assertRaises(GoogleAuthError):
            verify_credential("jwt")

"""Telegram profiliga email bog'lash: begona profil parolini taxmin qilishdan himoya."""
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import translation

from .merge import LINK_FAIL_LIMIT, MergeError, link_email
from .models import User

PASSWORD = "Kuchli-Parol-77"


def tg_profile(tg_id):
    user = User.objects.create_user(f"tg_{tg_id}", telegram_id=tg_id)
    user.set_unusable_password()
    user.save()
    return user


class LinkEmailBruteForceTests(TestCase):
    def setUp(self):
        cache.clear()
        translation.activate("en")
        self.addCleanup(translation.deactivate)
        self.victim = User.objects.create_user("site", email="victim@mail.uz", password=PASSWORD)

    def test_target_locked_after_limit_even_with_right_password(self):
        attacker = tg_profile(9001)
        for _i in range(LINK_FAIL_LIMIT):
            with self.assertRaisesMessage(MergeError, "password of that account"):
                link_email(attacker, email="victim@mail.uz", password="xato-parol")
        with self.assertRaisesMessage(MergeError, "Too many attempts"):
            link_email(attacker, email="victim@mail.uz", password=PASSWORD)
        self.victim.refresh_from_db()
        self.assertIsNone(self.victim.telegram_id)

    def test_new_telegram_profiles_do_not_reset_target_limit(self):
        for tg_id in range(100, 100 + LINK_FAIL_LIMIT):
            with self.assertRaises(MergeError):
                link_email(tg_profile(tg_id), email="victim@mail.uz", password="xato-parol")
        with self.assertRaisesMessage(MergeError, "Too many attempts"):
            link_email(tg_profile(999), email="victim@mail.uz", password=PASSWORD)

    def test_success_resets_counter(self):
        user = tg_profile(9002)
        with self.assertRaises(MergeError):
            link_email(user, email="victim@mail.uz", password="xato-parol")
        self.assertEqual(link_email(user, email="victim@mail.uz", password=PASSWORD).pk, self.victim.pk)
        self.assertIsNone(cache.get(f"link-email-fail:target:{self.victim.pk}"))

    @override_settings(RATELIMIT_ENABLED=True)
    def test_view_is_rate_limited_per_ip(self):
        user = tg_profile(9003)
        self.client.force_login(user)
        url = reverse("accounts:link_email")
        for _i in range(10):
            self.client.post(url, {"email": "nobody@mail.uz", "password": "x", "password2": "y"})
        # Limit tugagan: to'g'ri ma'lumot bilan ham bog'lanmaydi
        self.client.post(url, {"email": "nobody@mail.uz", "password": PASSWORD, "password2": PASSWORD})
        user.refresh_from_db()
        self.assertFalse(user.email)

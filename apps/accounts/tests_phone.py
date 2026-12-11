"""
Mijoz kirishi (telefon + SMS kod), Xodimlar kirishi (login + parol), SMS limiti (3/soat), sandbox rejimi,
kabinetda raqamni almashtirish, 180 kun nofaol raqamni qayta ajratish va Telegram bilan sinxronlash.

    python manage.py test apps.accounts.tests_phone
"""
import json
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone, translation

from apps.accounts.models import Address

User = get_user_model()
PHONE = "+998901234567"


@override_settings(SMS_TEST_MODE=True, LOGIN_SMS_PER_HOUR=3, PHONE_RECYCLE_DAYS=180)
class PhoneAuthBase(TestCase):
    def setUp(self):
        super().setUp()
        cache.clear()
        translation.activate("uz")

    def post(self, name, payload):
        return self.client.post(reverse(name), json.dumps(payload), content_type="application/json")

    def start(self, phone="+998 90 123 45 67"):
        cache.delete(f"otp:cool:{PHONE}")  # 60 s qayta yuborish taymerini o'tkazib yuboramiz
        return self.post("accounts:phone_start", {"phone": phone})


class CustomerFlowTests(PhoneAuthBase):
    def test_new_number_opens_registration_and_shows_test_code(self):
        res = self.start()
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(data["mode"], "register")
        self.assertRegex(data["debugCode"], r"^\d{4}$")

        res = self.post("accounts:phone_verify", {
            "phone": PHONE, "code": data["debugCode"], "name": "Aziza", "gender": "female", "birthDate": "1998-04-12",
        })
        self.assertEqual(res.status_code, 201, res.content)
        user = User.objects.get(phone=PHONE)
        self.assertEqual((user.first_name, user.gender, str(user.birth_date)), ("Aziza", "female", "1998-04-12"))
        self.assertTrue(user.is_customer and user.phone_verified_at and not user.has_usable_password())
        self.assertEqual(int(self.client.session["_auth_user_id"]), user.pk)

    def test_registration_requires_profile_fields(self):
        code = self.start().json()["debugCode"]
        res = self.post("accounts:phone_verify", {"phone": PHONE, "code": code})
        self.assertEqual(set(res.json()["errors"]), {"name", "gender", "birthDate"})
        self.assertFalse(User.objects.filter(phone=PHONE).exists())

    def test_existing_number_logs_in_with_code_only(self):
        user = User.objects.create_user(username="old", phone=PHONE, first_name="Ali")
        data = self.start().json()
        self.assertEqual(data["mode"], "login")
        res = self.post("accounts:phone_verify", {"phone": PHONE, "code": "0000" if data["debugCode"] != "0000" else "1111"})
        self.assertEqual(res.status_code, 400)
        res = self.post("accounts:phone_verify", {"phone": PHONE, "code": data["debugCode"]})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(int(self.client.session["_auth_user_id"]), user.pk)

    def test_sms_limit_three_per_hour(self):
        for _i in range(3):
            self.assertEqual(self.start().status_code, 200)
        res = self.start()
        self.assertEqual(res.status_code, 429)
        self.assertIn("3/3", res.json()["errors"]["form"])
        self.assertIn("limiti tugadi", res.json()["errors"]["form"])

    @override_settings(SMS_TEST_MODE=False)
    def test_live_mode_hides_code(self):
        self.assertNotIn("debugCode", self.start().json())

    def test_staff_phone_logs_in_as_separate_customer(self):
        """Xodim shaxsiy raqami bilan SMS orqali — oddiy mijoz; login + parol bilan — ish paneli."""
        staff = User.objects.create_user(username="kuryer1", phone=PHONE, role=User.Role.COURIER, password="x-Strong-pass-1")
        data = self.start().json()
        self.assertEqual(data["mode"], "register")  # xodim hisobi bu oqimda ko'rinmaydi
        res = self.post("accounts:phone_verify", {
            "phone": PHONE, "code": data["debugCode"], "name": "Sardor", "gender": "male", "birthDate": "1995-05-05",
        })
        self.assertEqual(res.status_code, 201, res.content)
        customer = User.objects.get(phone=PHONE, role=User.Role.CUSTOMER)
        self.assertNotEqual(customer.pk, staff.pk)
        self.assertEqual(res.json()["user"]["role"], "customer")
        self.assertEqual(int(self.client.session["_auth_user_id"]), customer.pk)
        staff.refresh_from_db()
        self.assertEqual(staff.phone, PHONE)  # ish hisobi o'zgarmadi

        # Keyingi safar SMS orqali — yana o'sha mijoz profili
        self.client.logout()
        data = self.start().json()
        self.assertEqual(data["mode"], "login")
        res = self.post("accounts:phone_verify", {"phone": PHONE, "code": data["debugCode"]})
        self.assertEqual(int(self.client.session["_auth_user_id"]), customer.pk)

        # Xodimlar kirishi: login yoki telefon + parol → kuryer paneli
        self.client.logout()
        for ident in ("kuryer1", PHONE):
            res = self.post("accounts:login", {"identifier": ident, "password": "x-Strong-pass-1", "staff": True})
            self.assertEqual(res.status_code, 200, res.content)
            self.assertEqual(res.json()["user"]["role"], "courier")
            self.client.logout()

    def test_phone_unique_within_each_group(self):
        from django.db import IntegrityError, transaction

        User.objects.create_user(username="m1", phone=PHONE)
        User.objects.create_user(username="k1", phone=PHONE, role=User.Role.MANAGER)  # ruxsat
        with self.assertRaises(IntegrityError), transaction.atomic():
            User.objects.create_user(username="m2", phone=PHONE)


class StaleNumberTests(PhoneAuthBase):
    def test_inactive_number_is_recycled_with_archived_addresses(self):
        old = User.objects.create_user(username="old", phone=PHONE, first_name="Eski")
        long_ago = timezone.now() - timedelta(days=200)
        User.objects.filter(pk=old.pk).update(last_login=long_ago, date_joined=long_ago)
        Address.objects.create(user=old, address_text="Chilonzor", latitude=41.3, longitude=69.2, is_default=True)

        data = self.start().json()
        self.assertEqual((data["mode"], data["recycled"]), ("register", True))
        res = self.post("accounts:phone_verify", {
            "phone": PHONE, "code": data["debugCode"], "name": "Yangi", "gender": "male", "birthDate": "2000-01-01",
        })
        self.assertEqual(res.status_code, 201, res.content)
        old.refresh_from_db()
        self.assertIsNone(old.phone)
        self.assertEqual(old.previous_phone, PHONE)
        self.assertTrue(Address.objects.get(user=old).is_archived)
        new = User.objects.get(phone=PHONE)
        self.assertNotEqual(new.pk, old.pk)
        self.assertFalse(Address.objects.filter(user=new).exists())


class StaffTabTests(PhoneAuthBase):
    def test_staff_tab_rejects_customers_and_accepts_employees(self):
        User.objects.create_user(username="mijoz", password="Pizza-Secret-2026")
        User.objects.create_user(username="menejer", password="Pizza-Secret-2026", role=User.Role.MANAGER)
        res = self.post("accounts:login", {"identifier": "mijoz", "password": "Pizza-Secret-2026", "staff": True})
        self.assertEqual(res.status_code, 400)
        res = self.post("accounts:login", {"identifier": "menejer", "password": "Pizza-Secret-2026", "staff": True})
        self.assertEqual(res.status_code, 200)


class ChangePhoneTests(PhoneAuthBase):
    def test_customer_changes_phone_with_sms(self):
        user = User.objects.create_user(username="ali", phone="+998911111111")
        self.client.force_login(user)
        cache.delete("otp:cool:+998922222222")
        data = self.post("accounts:phone_change_send", {"phone": "+998 92 222 22 22"}).json()
        self.assertTrue(data["ok"])
        res = self.post("accounts:phone_change_verify", {"phone": "+998922222222", "code": data["debugCode"]})
        self.assertEqual(res.status_code, 200, res.content)
        user.refresh_from_db()
        self.assertEqual((user.phone, user.previous_phone), ("+998922222222", "+998911111111"))

    def test_taken_number_is_refused(self):
        User.objects.create_user(username="band", phone="+998922222222")
        user = User.objects.create_user(username="ali", phone="+998911111111")
        self.client.force_login(user)
        res = self.post("accounts:phone_change_send", {"phone": "+998922222222"})
        self.assertEqual(res.status_code, 400)


class TelegramSyncTests(PhoneAuthBase):
    def test_bot_contact_links_to_sms_verified_site_account(self):
        from apps.accounts.telegram_auth import link_telegram_user

        site_user = User.objects.create_user(username="sayt", phone=PHONE, password="Pizza-Secret-2026",
                                             phone_verified_at=timezone.now())
        linked = link_telegram_user({"id": 777, "first_name": "Ali"}, phone=PHONE)
        self.assertEqual(linked.pk, site_user.pk)
        site_user.refresh_from_db()
        self.assertEqual(site_user.telegram_id, 777)

"""
Ko'p filialli tizim testlari: bitta baza, bir martalik parol va majburiy almashtirish, qat'iy rollar ajratish,
filial bo'yicha ko'rinish, majburiy GPS va avtomatik kuryer taqsimlash, naqd / karta hisobotlari, Audit Log,
karta / Click to'lovi, mijozga kuryer xaritasi va Telegram profilini email bilan birlashtirish.
"""
import json
from datetime import time
from decimal import Decimal
from unittest import mock

from django.db import DatabaseError, connections, router
from django.urls import reverse

from apps.audit.models import AuditLog
from apps.notifications import telegram
from apps.orders.models import Order
from apps.orders.services import place_order
from apps.orders.tests import NEAR, WED_13, CheckoutBase, User

from .models import Branch, CourierLocation
from .services import nearest_branch


def post(client, url, body):
    return client.post(url, json.dumps(body), content_type="application/json")


class BranchBase(CheckoutBase):
    def setUp(self):
        super().setUp()
        # Ikkinchi filial — shahar narigi chetida
        self.far_branch = Branch.objects.create(
            name="Chilonzor", address="Uzoq", latitude=Decimal("41.275000"), longitude=Decimal("69.200000"),
            opening_time=time(0, 0), closing_time=time(23, 59),
        )
        self.admin = User.objects.create_user("boss", password="x", role=User.Role.SUPER_ADMIN)
        self.manager = User.objects.create_user("mgr", password="x", role=User.Role.MANAGER, branch=self.branch)
        self.far_manager = User.objects.create_user("mgr2", password="x", role=User.Role.MANAGER, branch=self.far_branch)
        self.courier = User.objects.create_user("kur", password="x", role=User.Role.COURIER, branch=self.branch)
        patcher = mock.patch.object(telegram, "run_in_background", side_effect=lambda fn, *a: None)
        patcher.start()
        self.addCleanup(patcher.stop)


class DatabaseSplitTests(BranchBase):
    def test_single_database(self):
        # Bitta baza: buyurtma, bonus va foydalanuvchi bitta tranzaksiyada (to'liq atomar)
        for model in (User, AuditLog, Order, Branch):
            self.assertEqual(router.db_for_write(model), "default")

    def test_password_is_hashed(self):
        self.assertFalse(self.manager.password.startswith("x"))
        self.assertIn("$", self.manager.password)

    def test_audit_log_is_append_only(self):
        log = AuditLog.objects.create(action=AuditLog.Action.LOGIN, actor_repr="x")
        # Kodda ham...
        with self.assertRaises(PermissionError):
            AuditLog.objects.filter(pk=log.pk).update(note="hack")
        # ...bazada ham (trigger): to'g'ridan-to'g'ri SQL bilan ham o'zgartirib / o'chirib bo'lmaydi
        with connections["default"].cursor() as cur:
            with self.assertRaises(DatabaseError):
                cur.execute("UPDATE audit_auditlog SET note = 'hack' WHERE id = %s", [log.pk])
            with self.assertRaises(DatabaseError):
                cur.execute("DELETE FROM audit_auditlog WHERE id = %s", [log.pk])


class TemporaryPasswordTests(BranchBase):
    def test_manager_creates_courier_in_own_branch_with_one_time_password(self):
        self.client.force_login(self.manager)
        res = self.client.post(reverse("dashboard:staff"), {
            "action": "create", "username": "yangi", "first_name": "Ali", "role": "courier",
            "branch": self.far_branch.pk,  # boshqa filial — e'tiborga olinmaydi
        })
        user = User.objects.get(username="yangi")
        self.assertEqual((user.branch_id, user.role, user.must_change_password, user.created_by_id),
                         (self.branch.pk, User.Role.COURIER, True, self.manager.pk))
        temp = res.context["temp_password"]
        self.assertTrue(user.check_password(temp))
        self.assertIn("no-store", res["Cache-Control"])
        self.assertTrue(AuditLog.objects.filter(action=AuditLog.Action.CREATE, object_id=str(user.pk)).exists())

    def test_manager_cannot_create_managers(self):
        self.client.force_login(self.manager)
        self.client.post(reverse("dashboard:staff"), {"action": "create", "username": "m3", "first_name": "M", "role": "manager"})
        self.assertFalse(User.objects.filter(username="m3").exists())

    def test_reset_gives_new_temp_password_and_forces_change(self):
        self.client.force_login(self.admin)
        res = self.client.post(reverse("dashboard:staff"), {"action": "reset", "id": self.courier.pk})
        self.courier.refresh_from_db()
        self.assertTrue(self.courier.must_change_password)
        self.assertTrue(self.courier.check_password(res.context["temp_password"]))
        self.assertTrue(AuditLog.objects.filter(action=AuditLog.Action.PASSWORD_RESET).exists())

    def test_other_branch_manager_cannot_reset(self):
        self.client.force_login(self.far_manager)
        res = self.client.post(reverse("dashboard:staff"), {"action": "reset", "id": self.courier.pk})
        self.assertIn(res.status_code, (403, 404))
        self.courier.refresh_from_db()
        self.assertFalse(self.courier.must_change_password)

    def test_forced_password_change_blocks_panels_until_done(self):
        self.courier.set_password("Temp-1234-abcd")
        self.courier.must_change_password = True
        self.courier.save()
        self.client.force_login(self.courier)
        res = self.client.get(reverse("dashboard:courier_home"))
        self.assertRedirects(res, reverse("accounts:password_change"), fetch_redirect_response=False)
        self.assertEqual(self.client.get(reverse("dashboard:courier_feed")).status_code, 403)
        # Vaqtinchalik parolni qayta qo'yib bo'lmaydi
        self.client.post(reverse("accounts:password_change"), {"current": "Temp-1234-abcd", "new1": "Temp-1234-abcd", "new2": "Temp-1234-abcd"})
        self.courier.refresh_from_db()
        self.assertTrue(self.courier.must_change_password)
        self.client.post(reverse("accounts:password_change"), {"current": "Temp-1234-abcd", "new1": "Shaxsiy-Parol-2026", "new2": "Shaxsiy-Parol-2026"})
        self.courier.refresh_from_db()
        self.assertFalse(self.courier.must_change_password)
        self.assertTrue(self.courier.check_password("Shaxsiy-Parol-2026"))
        self.assertEqual(self.client.get(reverse("dashboard:courier_home")).status_code, 200)

    def test_staff_login_page_and_lockout_notice(self):
        res = self.client.get(reverse("accounts:staff_login"))
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, "15")


class RoleSeparationTests(BranchBase):
    def test_staff_never_see_customer_menu(self):
        for user in (self.admin, self.manager, self.courier):
            with self.subTest(role=user.role):
                self.client.force_login(user)
                res = self.client.get(reverse("core:home"))
                self.assertEqual(res.status_code, 302)
                self.assertNotIn(res["Location"], ("/", reverse("core:home")))

    def test_staff_cannot_place_orders(self):
        self.client.force_login(self.manager)
        res = post(self.client, reverse("orders:place"), self.data())
        self.assertEqual(res.status_code, 403)
        self.assertFalse(Order.objects.exists())


class BranchScopeTests(BranchBase):
    def test_order_goes_to_nearest_branch(self):
        self.assertEqual(nearest_branch(NEAR["lat"], NEAR["lng"]), self.branch)
        order = place_order(self.data(), self.customer, now=WED_13)
        self.assertEqual(order.branch, self.branch)

    def test_manager_sees_only_own_branch(self):
        order = place_order(self.data(), self.customer, now=WED_13)
        self.client.force_login(self.far_manager)
        feed = self.client.get(reverse("dashboard:manager_feed")).json()
        self.assertNotIn(order.pk, [o["id"] for o in feed["orders"]])
        self.assertNotIn("kur", [c["name"] for c in feed["couriers"]])
        res = post(self.client, reverse("dashboard:manager_action"), {"action": "assign", "order": order.pk, "courier": self.courier.pk})
        self.assertEqual(res.status_code, 404)
        self.client.force_login(self.manager)
        feed = self.client.get(reverse("dashboard:manager_feed")).json()
        self.assertIn(order.pk, [o["id"] for o in feed["orders"]])

    def test_super_admin_picks_branch(self):
        order = place_order(self.data(), self.customer, now=WED_13)
        self.client.force_login(self.admin)
        url = reverse("dashboard:manager_feed")
        self.assertIn(order.pk, [o["id"] for o in self.client.get(url, {"branch": self.branch.pk}).json()["orders"]])
        self.assertNotIn(order.pk, [o["id"] for o in self.client.get(url, {"branch": self.far_branch.pk}).json()["orders"]])
        page = self.client.get(reverse("dashboard:branch_detail", args=[self.branch.pk]))
        self.assertContains(page, "kur")
        self.assertContains(page, "mgr")
        self.assertNotContains(page, "mgr2")

    def test_super_admin_creates_branch_with_map_point(self):
        self.client.force_login(self.admin)
        self.client.post(reverse("dashboard:branches"), {
            "name": "Yunusobod", "address": "Amir Temur 1", "latitude": "41.36", "longitude": "69.28",
            "opening_time": "10:00", "closing_time": "23:00", "card_number": "8600 1234 5678 9012",
            "card_holder": "PIZZA LLC", "is_active": "on", "sort_order": 0,
        })
        b = Branch.objects.get(name="Yunusobod")
        self.assertEqual((b.latitude, b.card_number), (Decimal("41.360000"), "8600 1234 5678 9012"))
        self.client.force_login(self.manager)
        self.assertEqual(self.client.get(reverse("dashboard:branches")).status_code, 403)


class CourierGpsTests(BranchBase):
    def test_online_requires_fresh_gps(self):
        self.client.force_login(self.courier)
        act = reverse("dashboard:courier_action")
        self.assertEqual(post(self.client, act, {"action": "online"}).status_code, 409)
        res = post(self.client, reverse("dashboard:courier_location"), {"lat": 41.312, "lng": 69.241, "accuracy": 15})
        self.assertTrue(res.json()["gps"]["fresh"])
        self.assertTrue(post(self.client, act, {"action": "online"}).json()["online"])
        loc = CourierLocation.objects.get(courier_id=self.courier.pk)
        self.assertEqual(loc.latitude, Decimal("41.312000"))

    def test_bad_coordinates_rejected(self):
        self.client.force_login(self.courier)
        url = reverse("dashboard:courier_location")
        self.assertEqual(post(self.client, url, {"lat": "NaN", "lng": 1}).status_code, 400)
        self.assertEqual(post(self.client, url, {"lat": 95, "lng": 1}).status_code, 400)
        self.assertEqual(post(self.client, url, {"lat": 41.3, "lng": 69.2, "accuracy": 99999}).status_code, 400)
        self.assertFalse(CourierLocation.objects.exists())

    def test_order_auto_assigned_to_nearest_free_online_courier(self):
        near = self.courier
        far = User.objects.create_user("kur_far", password="x", role=User.Role.COURIER, branch=self.branch)
        other_branch = User.objects.create_user("kur_b2", password="x", role=User.Role.COURIER, branch=self.far_branch)
        for c, lat in ((near, Decimal("41.312")), (far, Decimal("41.40")), (other_branch, Decimal("41.3111"))):
            self.gps(c, lat=lat)
            c.is_online = True
            c.save()
        order = place_order(self.data(), self.customer, now=WED_13)
        order.refresh_from_db()
        self.assertEqual(order.courier_id, near.pk)

    def test_no_gps_no_auto_assign(self):
        self.courier.is_online = True
        self.courier.save()
        order = place_order(self.data(), self.customer, now=WED_13)
        order.refresh_from_db()
        self.assertIsNone(order.courier_id)


class FinanceTests(BranchBase):
    def deliver(self, payment):
        order = place_order(self.data(payment=payment), self.customer, now=WED_13)
        Order.objects.filter(pk=order.pk).update(
            courier=self.courier, status=Order.Status.DELIVERED, payment_status=Order.PaymentStatus.PAID,
        )
        return order

    def test_cash_goes_to_courier_balance_until_accepted(self):
        cash = self.deliver("cash")
        self.deliver("card")
        self.client.force_login(self.courier)
        report = self.client.get(reverse("dashboard:courier_feed")).json()["report"]
        self.assertEqual((report["cashDue"], report["cashDueCount"]), (float(cash.total), 1))
        self.client.force_login(self.manager)
        res = post(self.client, reverse("dashboard:manager_action"), {"action": "accept_cash", "courier": self.courier.pk})
        self.assertEqual(res.status_code, 200)
        cash.refresh_from_db()
        self.assertEqual((cash.cash_handed_over, cash.cash_received_by_id), (True, self.manager.pk))
        self.assertTrue(AuditLog.objects.filter(action=AuditLog.Action.CASH_HANDOVER).exists())

    def test_finance_split_by_branch(self):
        cash = self.deliver("cash")
        card = self.deliver("card")
        self.client.force_login(self.admin)
        res = self.client.get(reverse("dashboard:finance"), {"period": "all"})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.context["totals"]["cash"], cash.total)
        self.assertEqual(res.context["totals"]["card"], card.total)
        # Boshqa filial menejeri bu pullarni ko'rmaydi
        self.client.force_login(self.far_manager)
        res = self.client.get(reverse("dashboard:finance"), {"period": "all"})
        self.assertEqual(res.context["totals"]["total"], 0)

    def test_audit_page_only_for_super_admin(self):
        self.client.force_login(self.manager)
        self.assertEqual(self.client.get(reverse("dashboard:audit")).status_code, 403)
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(reverse("dashboard:audit")).status_code, 200)


class CardPaymentTests(BranchBase):
    def setUp(self):
        super().setUp()
        self.branch.card_number = "8600123412341234"
        self.branch.card_holder = "PIZZA"
        self.branch.save()

    def test_card_order_pays_via_branch_card_and_manager_confirms(self):
        self.client.force_login(self.customer)
        res = post(self.client, reverse("orders:place"), self.data(payment="card"))
        self.assertEqual(res.status_code, 201, res.content)
        order = Order.objects.get()
        self.assertEqual(order.status, Order.Status.PENDING_PAYMENT)
        self.assertEqual(res.json()["order"]["payUrl"], reverse("orders:pay", args=[order.public_id]))
        page = self.client.get(res.json()["order"]["payUrl"])
        self.assertContains(page, "8600 1234 1234 1234")
        self.client.post(reverse("orders:pay_claim", args=[order.public_id]))
        order.refresh_from_db()
        self.assertIsNotNone(order.payment_claimed_at)
        # Menejer: to'lov tushdi
        self.client.force_login(self.manager)
        feed = self.client.get(reverse("dashboard:manager_feed")).json()
        self.assertEqual([o["id"] for o in feed["awaitingPayment"]], [order.pk])
        post(self.client, reverse("dashboard:manager_action"), {"action": "confirm_payment", "order": order.pk})
        order.refresh_from_db()
        self.assertEqual((order.status, order.payment_status), (Order.Status.ACCEPTED, Order.PaymentStatus.PAID))


class TrackingMapTests(BranchBase):
    def test_courier_position_visible_only_on_the_way(self):
        order = place_order(self.data(), self.customer, now=WED_13)
        Order.objects.filter(pk=order.pk).update(courier=self.courier)
        self.gps(self.courier, lat=Decimal("41.315"))
        url = reverse("orders:courier_location", args=[order.public_id])
        self.client.force_login(self.customer)
        self.assertIsNone(self.client.get(url).json()["courier"])
        Order.objects.filter(pk=order.pk).update(status=Order.Status.ON_THE_WAY)
        data = self.client.get(url).json()
        self.assertEqual(data["courier"]["lat"], 41.315)
        self.assertEqual(data["branch"]["name"], self.branch.name)

    def test_stranger_with_link_sees_status_but_not_address_or_courier(self):
        order = place_order(self.data(), self.customer, now=WED_13)
        Order.objects.filter(pk=order.pk).update(courier=self.courier, status=Order.Status.ON_THE_WAY)
        self.gps(self.courier, lat=Decimal("41.315"))
        # Havola tarqalib ketgan: begona brauzer (login yo'q)
        self.assertEqual(self.client.get(reverse("orders:courier_location", args=[order.public_id])).status_code, 403)
        page = self.client.get(reverse("orders:track", args=[order.public_id]))
        self.assertEqual(page.status_code, 200)
        self.assertNotContains(page, "Amir Temur")
        self.assertNotContains(page, "trackMap(")
        self.assertEqual(self.client.get(reverse("orders:status", args=[order.public_id])).status_code, 200)

    def test_owner_key_from_telegram_link_opens_private_data(self):
        from apps.orders.views import private_track_path

        order = place_order(self.data(), self.customer, now=WED_13)
        Order.objects.filter(pk=order.pk).update(courier=self.courier, status=Order.Status.ON_THE_WAY)
        self.gps(self.courier, lat=Decimal("41.315"))
        # Noto'g'ri kalit — ruxsat yo'q
        self.client.get(reverse("orders:track", args=[order.public_id]) + "?k=soxta")
        self.assertEqual(self.client.get(reverse("orders:courier_location", args=[order.public_id])).status_code, 403)
        # Telegram xabaridagi havola (Telegram ichki brauzeri — login yo'q)
        page = self.client.get(private_track_path(order))
        self.assertContains(page, "Amir Temur")
        data = self.client.get(reverse("orders:courier_location", args=[order.public_id])).json()
        self.assertEqual(data["courier"]["lat"], 41.315)

    def test_staff_sees_private_data(self):
        order = place_order(self.data(), self.customer, now=WED_13)
        self.client.force_login(self.manager)
        self.assertEqual(self.client.get(reverse("orders:courier_location", args=[order.public_id])).status_code, 200)

    def test_stranger_cannot_claim_payment(self):
        order = place_order(self.data(payment="card"), self.customer, now=WED_13)
        self.assertEqual(order.status, Order.Status.PENDING_PAYMENT)
        self.client.post(reverse("orders:pay_claim", args=[order.public_id]))
        order.refresh_from_db()
        self.assertIsNone(order.payment_claimed_at)
        self.assertNotContains(self.client.get(reverse("orders:pay", args=[order.public_id])), "pay/claim/")


class LinkEmailTests(BranchBase):
    def test_telegram_profile_links_email(self):
        tg_user = User.objects.create_user("tg_1", telegram_id=9001)
        tg_user.set_unusable_password()
        tg_user.save()
        self.client.force_login(tg_user)
        self.client.post(reverse("accounts:link_email"), {"email": "a@b.uz", "password": "Kuchli-Parol-77", "password2": "Kuchli-Parol-77"})
        tg_user.refresh_from_db()
        self.assertEqual(tg_user.email, "a@b.uz")
        self.assertTrue(tg_user.check_password("Kuchli-Parol-77"))

    def test_merge_into_existing_site_account(self):
        site_user = User.objects.create_user("site", email="s@b.uz", password="Kuchli-Parol-77", phone="+998907770000")
        tg_user = User.objects.create_user("tg_2", telegram_id=9002)
        tg_user.set_unusable_password()
        tg_user.save()
        order = Order.objects.create(user=tg_user, customer_name="A", phone="+998907770000", total=1)
        self.client.force_login(tg_user)
        self.client.post(reverse("accounts:link_email"), {"email": "s@b.uz", "password": "Kuchli-Parol-77"})
        site_user.refresh_from_db()
        order.refresh_from_db()
        self.assertEqual((site_user.telegram_id, order.user_id), (9002, site_user.pk))
        self.assertFalse(User.objects.filter(pk=tg_user.pk).exists())


class AccountSwitchTests(BranchBase):
    """Qurilmada vaqtinchalik parolli xodim qolgan bo'lsa ham boshqa hisob (Super Admin) bilan kirish mumkin."""

    def test_super_admin_can_log_in_over_temp_password_session(self):
        self.manager.must_change_password = True
        self.manager.save()
        self.admin.set_password("Boss-Parol-2026")
        self.admin.save()
        self.client.force_login(self.manager)
        page = self.client.get(reverse("accounts:staff_login"))
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, self.manager.display_name)
        res = self.client.post(reverse("accounts:staff_login"), {"identifier": "boss", "password": "Boss-Parol-2026"})
        self.assertRedirects(res, reverse("admin:index"), fetch_redirect_response=False)
        self.assertEqual(int(self.client.session["_auth_user_id"]), self.admin.pk)

    def test_logged_in_staff_still_redirected_to_panel(self):
        self.client.force_login(self.manager)
        res = self.client.get(reverse("accounts:staff_login"))
        self.assertRedirects(res, reverse("dashboard:manager_home"), fetch_redirect_response=False)
        # ...lekin "boshqa hisob bilan kirish" so'ralsa — forma ochiladi
        self.assertEqual(self.client.get(reverse("accounts:staff_login") + "?switch=1").status_code, 200)

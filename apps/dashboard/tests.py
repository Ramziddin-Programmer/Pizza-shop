"""Moliya hisoboti — Excel eksport (apps/dashboard/exports.py)."""
from io import BytesIO

from django.urls import reverse

from apps.audit.models import AuditLog
from apps.branches.tests import BranchBase
from apps.orders.models import Order
from apps.orders.services import place_order
from apps.orders.tests import WED_13


class FinanceExportTests(BranchBase):
    def setUp(self):
        super().setUp()
        self.order = place_order(self.data(), self.customer, now=WED_13)
        Order.objects.filter(pk=self.order.pk).update(status=Order.Status.DELIVERED, courier=self.courier, courier_tip=5000)
        self.far_order = place_order(self.data(), self.customer, now=WED_13)
        Order.objects.filter(pk=self.far_order.pk).update(branch=self.far_branch, status=Order.Status.DELIVERED)

    def workbook(self, res):
        from openpyxl import load_workbook

        self.assertEqual(res.status_code, 200, res.content[:200])
        self.assertIn("attachment;", res["Content-Disposition"])
        return load_workbook(BytesIO(res.content))

    def test_manager_gets_only_own_branch_without_customer_pii(self):
        self.client.force_login(self.manager)
        wb = self.workbook(self.client.get(reverse("dashboard:finance_export"), {"period": "all"}))
        self.assertEqual(wb.sheetnames, ["Buyurtmalar", "Kunlik tushum", "Kuryerlar"])
        orders = list(wb["Buyurtmalar"].iter_rows(min_row=2, values_only=True))
        self.assertEqual([r[0] for r in orders], [self.order.pk])  # boshqa filial buyurtmasi yo'q
        self.assertEqual(orders[0][12], float(self.order.total))
        # Mijozning telefoni, ismi va manzili hisobotga kirmaydi
        flat = " ".join(str(c) for ws in wb for row in ws.iter_rows(values_only=True) for c in row if c is not None)
        self.assertNotIn(self.order.phone, flat)
        self.assertNotIn("Amir Temur", flat)
        couriers = list(wb["Kuryerlar"].iter_rows(min_row=2, values_only=True))
        self.assertEqual(couriers[0][2], 1)
        self.assertTrue(AuditLog.objects.filter(action=AuditLog.Action.EXPORT, actor=self.manager).exists())

    def test_super_admin_gets_all_branches_sheet(self):
        self.client.force_login(self.admin)
        wb = self.workbook(self.client.get(reverse("dashboard:finance_export"), {"period": "today"}))
        self.assertIn("Filiallar", wb.sheetnames)
        ids = {r[0] for r in wb["Buyurtmalar"].iter_rows(min_row=2, values_only=True)}
        self.assertEqual(ids, {self.order.pk, self.far_order.pk})

    def test_courier_and_customer_cannot_export(self):
        for user in (self.courier, self.customer):
            self.client.force_login(user)
            self.assertEqual(self.client.get(reverse("dashboard:finance_export")).status_code, 403)


class DeleteAccountTests(BranchBase):
    """Mijoz o'z profilini o'chiradi (apps/accounts/deletion.py): profil o'chadi, buyurtmalar anonim qoladi."""

    def setUp(self):
        super().setUp()
        from apps.accounts.models import Address

        self.order = place_order(self.data(comment="3-qavat, Aziz aka"), self.customer, now=WED_13)
        Address.objects.create(user=self.customer, title="Uy", address_text="Amir Temur 1", latitude=41.3, longitude=69.2)
        self.url = reverse("accounts:delete_account")
        self.client.force_login(self.customer)

    def test_active_order_blocks_deletion(self):
        self.client.post(self.url, {"confirm": "yes"})
        self.assertTrue(type(self.customer).objects.filter(pk=self.customer.pk).exists())

    def test_confirmation_required(self):
        Order.objects.filter(pk=self.order.pk).update(status=Order.Status.DELIVERED)
        self.client.post(self.url, {})
        self.assertTrue(type(self.customer).objects.filter(pk=self.customer.pk).exists())

    def test_profile_deleted_and_orders_anonymized(self):
        from apps.accounts.models import Address

        Order.objects.filter(pk=self.order.pk).update(status=Order.Status.DELIVERED)
        res = self.client.post(self.url, {"confirm": "yes"})
        self.assertRedirects(res, reverse("core:home"), fetch_redirect_response=False)
        self.assertFalse(type(self.customer).objects.filter(pk=self.customer.pk).exists())
        self.assertFalse(Address.objects.filter(user_id=self.customer.pk).exists())
        order = Order.objects.get(pk=self.order.pk)  # hisob-kitob uchun qoladi
        self.assertIsNone(order.user_id)
        self.assertEqual(order.total, self.order.total)
        self.assertEqual((order.customer_name, order.phone, order.address_text, order.comment), ("O'chirilgan mijoz", "", "", ""))
        self.assertIsNone(order.latitude)
        self.assertIsNone(order.telegram_chat_id)
        log = AuditLog.objects.filter(action=AuditLog.Action.DELETE).latest("created_at")
        self.assertNotIn("Aziz", log.object_repr + log.note)
        # Sessiya yopildi
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_staff_cannot_use_customer_deletion(self):
        self.client.force_login(self.manager)
        self.assertEqual(self.client.post(self.url, {"confirm": "yes"}).status_code, 404)


class RetentionTests(BranchBase):
    """Saqlash muddati o'tgan shaxsiy ma'lumotlar tozalanadi (apps/core/retention.py)."""

    def test_old_closed_orders_lose_address_but_keep_money(self):
        from datetime import timedelta

        from django.utils import timezone

        from apps.core.retention import purge_personal_data

        old = place_order(self.data(comment="domofon 12"), self.customer, now=WED_13)
        fresh = place_order(self.data(), self.customer, now=WED_13)
        active_old = place_order(self.data(), self.customer, now=WED_13)
        long_ago = timezone.now() - timedelta(days=400)
        Order.objects.filter(pk__in=[old.pk, fresh.pk]).update(status=Order.Status.DELIVERED)
        Order.objects.filter(pk__in=[old.pk, active_old.pk]).update(created_at=long_ago)
        self.gps(self.courier)
        from apps.branches.models import CourierLocation

        CourierLocation.objects.update(updated_at=long_ago)

        done = purge_personal_data()
        self.assertEqual(done["orders_address"], 1)
        self.assertEqual(done["courier_gps"], 1)
        old.refresh_from_db()
        self.assertEqual((old.address_text, old.comment, old.latitude), ("", "", None))
        self.assertEqual(old.total, Order.objects.get(pk=fresh.pk).total)  # summa qoladi
        self.assertNotEqual(Order.objects.get(pk=fresh.pk).address_text, "")  # yangi — tegilmaydi
        self.assertNotEqual(Order.objects.get(pk=active_old.pk).address_text, "")  # faol — tegilmaydi
        # Ikkinchi marta — hech narsa qolmagan
        self.assertEqual(purge_personal_data()["orders_address"], 0)


class LegalPagesTests(BranchBase):
    """Oferta va Maxfiylik siyosati sahifalari, havolalar va buyurtmadagi rozilik (versiya)."""

    def test_pages_open_and_are_linked(self):
        from django.utils import translation

        with translation.override("uz"):
            offer, privacy = reverse("core:offer"), reverse("core:privacy")
            home = self.client.get(reverse("core:home"))
        self.assertContains(self.client.get(offer), "Ommaviy oferta")
        self.assertContains(self.client.get(privacy), "Maxfiylik siyosati")
        self.assertContains(home, f'href="{offer}"')
        self.assertContains(home, f'href="{privacy}"')

    def test_body_is_escaped(self):
        from apps.core.templatetags.pizza_tags import legal_body

        html = legal_body("## Sarlavha\n\n<script>x</script>\n\n- bir\n- ikki")
        self.assertIn("<h2", html)
        self.assertIn("<li>bir</li>", html)
        self.assertNotIn("<script>", html)

    def test_order_records_accepted_version(self):
        from apps.core.models import LegalPage

        place_order(self.data(), self.customer, now=WED_13)
        self.customer.refresh_from_db()
        self.assertEqual(self.customer.terms_version, "offer:1.0;privacy:1.0")
        self.assertIsNotNone(self.customer.terms_accepted_at)
        LegalPage.objects.filter(kind="privacy").update(version="1.1")
        place_order(self.data(), self.customer, now=WED_13)
        self.customer.refresh_from_db()
        self.assertEqual(self.customer.terms_version, "offer:1.0;privacy:1.1")


class AutoAssignTelegramGpsTests(BranchBase):
    """
    Telegram kuryeri bitta lokatsiya yuborib Online bo'ladi, GPS keyin yangilanmaydi (bir joyda turibdi).
    Avval 120 s dan keyin u "bo'sh" hisoblanmay, yangi buyurtma avtomatik biriktirilmas edi.
    """

    def go_online(self, minutes_ago):
        from datetime import timedelta

        from django.utils import timezone

        from apps.branches.models import CourierLocation

        self.gps(self.courier)
        CourierLocation.objects.filter(courier_id=self.courier.pk).update(updated_at=timezone.now() - timedelta(minutes=minutes_ago))
        type(self.courier).objects.filter(pk=self.courier.pk).update(is_online=True)

    def test_static_location_six_minutes_old_still_gets_order(self):
        self.go_online(minutes_ago=6)
        order = place_order(self.data(), self.customer, now=WED_13)
        order.refresh_from_db()
        self.assertEqual(order.courier_id, self.courier.pk)

    def test_very_old_gps_waits_then_gps_update_assigns(self):
        from apps.dashboard.staff_views import save_courier_location

        self.go_online(minutes_ago=20)
        order = place_order(self.data(), self.customer, now=WED_13)
        order.refresh_from_db()
        self.assertIsNone(order.courier_id)  # 20 daqiqa — telefon o'chgan bo'lishi mumkin
        self.courier.refresh_from_db()
        save_courier_location(self.courier, 41.31, 69.24)  # kuryer lokatsiyani yangiladi
        order.refresh_from_db()
        self.assertEqual(order.courier_id, self.courier.pk)

    def test_scheduler_assigns_waiting_orders(self):
        from datetime import timedelta

        from django.utils import timezone

        from apps.branches.models import CourierLocation
        from apps.branches.services import assign_all_waiting

        self.go_online(minutes_ago=20)
        order = place_order(self.data(), self.customer, now=WED_13)
        CourierLocation.objects.update(updated_at=timezone.now() - timedelta(minutes=1))
        self.assertEqual(assign_all_waiting(), 1)
        order.refresh_from_db()
        self.assertEqual(order.courier_id, self.courier.pk)


class BranchLocationTests(BranchBase):
    """Filial joylashuvini xaritadan o'zgartirish — faqat Super Admin."""

    def url(self):
        return reverse("dashboard:branch_location", args=[self.branch.pk])

    def post(self, body):
        import json

        return self.client.post(self.url(), json.dumps(body), content_type="application/json")

    def test_super_admin_moves_branch_and_it_is_audited(self):
        from decimal import Decimal

        self.client.force_login(self.admin)
        res = self.post({"lat": 41.299496, "lng": 69.240073})
        self.assertEqual(res.status_code, 200, res.content)
        self.branch.refresh_from_db()
        self.assertEqual((self.branch.latitude, self.branch.longitude), (Decimal("41.299496"), Decimal("69.240073")))
        log = AuditLog.objects.filter(object_type="branches.branch", action=AuditLog.Action.UPDATE).latest("created_at")
        self.assertIn("latitude", log.changes)
        # Filial sahifasida tugma bor
        page = self.client.get(reverse("dashboard:branch_detail", args=[self.branch.pk]))
        self.assertContains(page, self.url())

    def test_manager_and_courier_cannot_move_branch(self):
        before = (self.branch.latitude, self.branch.longitude)
        for user in (self.manager, self.courier):
            self.client.force_login(user)
            self.assertEqual(self.post({"lat": 41.2, "lng": 69.1}).status_code, 403)
        self.branch.refresh_from_db()
        self.assertEqual((self.branch.latitude, self.branch.longitude), before)

    def test_point_outside_uzbekistan_rejected(self):
        self.client.force_login(self.admin)
        self.assertEqual(self.post({"lat": 55.75, "lng": 37.61}).status_code, 400)  # Moskva
        self.assertEqual(self.post({"lat": "abc"}).status_code, 400)

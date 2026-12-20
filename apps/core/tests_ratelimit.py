"""Mijoz IP sini aniqlash: har doim to'g'ri IP qaytadi (django-axes uni PostgreSQL ning inet maydoniga yozadi)."""
from axes.models import AccessLog
from django.test import RequestFactory, SimpleTestCase, TestCase, override_settings

from apps.accounts.models import User
from apps.core.ratelimit import FALLBACK_IP, client_ip, trusted_client_ip


class ClientIpTests(SimpleTestCase):
    def setUp(self):
        self.rf = RequestFactory()

    def request(self, **meta):
        req = self.rf.get("/")
        req.META.pop("REMOTE_ADDR", None)
        req.META.update(meta)
        return req

    def test_remote_addr(self):
        req = self.request(REMOTE_ADDR="203.0.113.7")
        self.assertEqual(trusted_client_ip(req), "203.0.113.7")
        self.assertEqual(client_ip(req), "203.0.113.7")

    def test_missing_or_invalid_remote_addr_falls_back(self):
        for meta in ({}, {"REMOTE_ADDR": ""}, {"REMOTE_ADDR": "unknown"}):
            req = self.request(**meta)
            self.assertEqual(trusted_client_ip(req), FALLBACK_IP, meta)
            self.assertEqual(client_ip(req), FALLBACK_IP, meta)

    def test_forwarded_for_first_valid_value(self):
        req = self.request(REMOTE_ADDR="10.0.0.1", HTTP_X_FORWARDED_FOR="2001:db8::1, 10.0.0.1")
        self.assertEqual(client_ip(req), "2001:db8::1")
        # trusted_client_ip X-Forwarded-For ga ishonmaydi
        self.assertEqual(trusted_client_ip(req), "10.0.0.1")

    def test_invalid_forwarded_for_uses_remote_addr(self):
        req = self.request(REMOTE_ADDR="10.0.0.1", HTTP_X_FORWARDED_FOR="garbage")
        self.assertEqual(client_ip(req), "10.0.0.1")

    @override_settings(CLIENT_IP_HEADER="HTTP_CF_CONNECTING_IP")
    def test_client_ip_header(self):
        req = self.request(REMOTE_ADDR="10.0.0.1", HTTP_CF_CONNECTING_IP="198.51.100.4")
        self.assertEqual(trusted_client_ip(req), "198.51.100.4")
        self.assertEqual(client_ip(req), "198.51.100.4")

    @override_settings(CLIENT_IP_HEADER="HTTP_CF_CONNECTING_IP")
    def test_invalid_client_ip_header_uses_remote_addr(self):
        req = self.request(REMOTE_ADDR="10.0.0.1", HTTP_CF_CONNECTING_IP="not-an-ip")
        self.assertEqual(trusted_client_ip(req), "10.0.0.1")
        self.assertEqual(client_ip(req), "10.0.0.1")


class AxesAccessLogIpTests(TestCase):
    def test_force_login_stores_valid_ip(self):
        # force_login REMOTE_ADDR siz so'rov yuboradi: avval axes "unknown" yozardi va PostgreSQL da test yiqilardi.
        user = User.objects.create_user("iptest", password="x")
        self.client.force_login(user)
        self.assertEqual(list(AccessLog.objects.values_list("ip_address", flat=True)), [FALLBACK_IP])

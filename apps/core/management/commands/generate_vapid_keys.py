"""
PWA push-bildirishnomalar uchun VAPID kalitlari:

    python manage.py generate_vapid_keys

Chiqqan ikki qatorni .env ga qo'shing va saytni qayta ishga tushiring. Kalitni almashtirsangiz, eski obunalar
ishlamay qoladi (mijozlar "Xabar berish" ni qayta bosishi kerak).
"""
import base64

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from django.core.management.base import BaseCommand


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


class Command(BaseCommand):
    help = "Web Push uchun VAPID kalitlari juftligini yaratadi"

    def handle(self, *args, **options):
        key = ec.generate_private_key(ec.SECP256R1())
        private = key.private_numbers().private_value.to_bytes(32, "big")
        public = key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
        self.stdout.write(f"VAPID_PUBLIC_KEY={_b64(public)}")
        self.stdout.write(f"VAPID_PRIVATE_KEY={_b64(private)}")

"""
Ko'p filialli tizim:
  - Branch — filial: manzil, xaritadagi GPS (lat/lng), ish vaqti, rasmlar va karta / Click to'lovlari tushadigan karta;
  - BranchPhoto — filial rasmlari;
  - CourierLocation — kuryerning oxirgi GPS koordinatasi (kuryer paneli har bir necha soniyada yuboradi).
Hammasi `default` bazada. Xodim → filial bog'lanishi: accounts.User.branch (cheklovsiz FK).
"""
import re
from datetime import datetime, time, timedelta

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone

from apps.accounts.models import user_fk
from apps.core.geo import haversine_km
from apps.core.models import TimeStampedModel


def validate_card_number(value: str):
    digits = re.sub(r"\D", "", value or "")
    if digits and len(digits) != 16:
        raise ValidationError("Karta raqami 16 ta raqamdan iborat bo'lishi kerak.")


class BranchQuerySet(models.QuerySet):
    def active(self):
        return self.filter(is_active=True)


class Branch(TimeStampedModel):
    name = models.CharField("Nomi", max_length=100, unique=True)
    address = models.CharField("Manzil", max_length=255)
    phone = models.CharField("Telefon", max_length=20, blank=True)
    latitude = models.DecimalField("Kenglik (lat)", max_digits=9, decimal_places=6)
    longitude = models.DecimalField("Uzunlik (lng)", max_digits=9, decimal_places=6)
    opening_time = models.TimeField("Ochilish vaqti", default=time(10, 0))
    closing_time = models.TimeField("Yopilish vaqti", default=time(23, 0))
    # Karta / Click orqali to'lovlar shu kartaga tushadi (faqat Super Admin o'zgartiradi)
    card_number = models.CharField("Karta raqami", max_length=19, blank=True, validators=[validate_card_number])
    card_holder = models.CharField("Karta egasi", max_length=100, blank=True)
    click_link = models.URLField("Click to'lov havolasi", blank=True, help_text="Masalan: https://my.click.uz/services/pay?...")
    is_active = models.BooleanField("Faol", default=True, help_text="O'chirilsa — yangi buyurtma tushmaydi.")
    sort_order = models.PositiveSmallIntegerField("Tartib", default=0)

    objects = BranchQuerySet.as_manager()

    class Meta:
        verbose_name = "Filial"
        verbose_name_plural = "Filiallar"
        ordering = ("sort_order", "name")

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        digits = re.sub(r"\D", "", self.card_number or "")
        self.card_number = " ".join(digits[i:i + 4] for i in range(0, len(digits), 4))
        super().save(*args, **kwargs)

    @property
    def working_hours_display(self) -> str:
        if self.opening_time == self.closing_time:
            return "24/7"
        return f"{self.opening_time:%H:%M} – {self.closing_time:%H:%M}"

    def is_open(self, at: datetime | None = None) -> bool:
        now = timezone.localtime(at).time() if at else timezone.localtime().time()
        if self.opening_time == self.closing_time:
            return True  # 24/7
        if self.opening_time < self.closing_time:
            return self.opening_time <= now < self.closing_time
        return now >= self.opening_time or now < self.closing_time

    def distance_km(self, lat, lng) -> float:
        return haversine_km(self.latitude, self.longitude, lat, lng)

    @property
    def coords(self) -> dict:
        return {"lat": float(self.latitude), "lng": float(self.longitude)}

    @property
    def card_masked(self) -> str:
        """Ro'yxatlar uchun: 8600 •••• •••• 1234 (to'liq raqam faqat to'lov sahifasida va tahrirlashda)."""
        digits = re.sub(r"\D", "", self.card_number or "")
        return f"{digits[:4]} •••• •••• {digits[-4:]}" if len(digits) == 16 else ""

    def to_public(self) -> dict:
        """Mijoz brauzeriga (savatcha: eng yaqin filial, olib ketish uchun tanlash). Karta raqami yo'q."""
        photo = next(iter(self.photos.all()), None)
        return {
            "id": self.pk,
            "name": self.name,
            "address": self.address,
            "phone": self.phone,
            "lat": float(self.latitude),
            "lng": float(self.longitude),
            "hours": self.working_hours_display,
            "open": self.is_open(),
            "photo": photo.image.url if photo and photo.image else "",
        }


class BranchPhoto(models.Model):
    branch = models.ForeignKey(Branch, on_delete=models.CASCADE, related_name="photos", verbose_name="Filial")
    image = models.ImageField("Rasm", upload_to="branches/")
    sort_order = models.PositiveSmallIntegerField("Tartib", default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Filial rasmi"
        verbose_name_plural = "Filial rasmlari"
        ordering = ("sort_order", "pk")

    def __str__(self):
        return f"{self.branch} — rasm #{self.pk}"


class CourierLocation(models.Model):
    """Kuryerning oxirgi joylashuvi. GPS yoqilmagan / eskirgan bo'lsa — kuryerga buyurtma biriktirilmaydi."""

    courier = user_fk(related_name="gps", verbose_name="Kuryer", null=False, one_to_one=True)
    latitude = models.DecimalField("Kenglik", max_digits=9, decimal_places=6)
    longitude = models.DecimalField("Uzunlik", max_digits=9, decimal_places=6)
    accuracy = models.PositiveIntegerField("Aniqlik (m)", null=True, blank=True)
    heading = models.SmallIntegerField("Yo'nalish (°)", null=True, blank=True)
    speed = models.DecimalField("Tezlik (m/s)", max_digits=6, decimal_places=2, null=True, blank=True)
    updated_at = models.DateTimeField("Yangilangan", db_index=True)
    # Telegram jonli lokatsiyasi qachongacha ulashiladi (muddati tugashidan oldin kuryerga eslatma)
    live_until = models.DateTimeField("Jonli lokatsiya tugashi", null=True, blank=True)
    live_reminded_at = models.DateTimeField("Eslatma yuborildi", null=True, blank=True)

    class Meta:
        verbose_name = "Kuryer joylashuvi"
        verbose_name_plural = "Kuryerlar joylashuvi"

    def __str__(self):
        return f"{self.courier_id}: {self.latitude}, {self.longitude}"

    @staticmethod
    def fresh_since():
        return timezone.now() - timedelta(seconds=settings.COURIER_GPS_FRESH_SECONDS)

    @property
    def is_fresh(self) -> bool:
        return self.updated_at >= self.fresh_since()

    def to_public(self) -> dict:
        return {
            "lat": float(self.latitude),
            "lng": float(self.longitude),
            "accuracy": self.accuracy,
            "heading": self.heading,
            "updatedAt": timezone.localtime(self.updated_at).isoformat(),
            "fresh": self.is_fresh,
        }


class CourierShift(models.Model):
    """
    Kuryerning ish smenasi: "Ishni boshlash" (Online) → "Ishni tugatish" (Offline). Smena yopilganda shu vaqt oralig'ida
    yetkazilgan buyurtmalar natijasi saqlab qo'yiladi (keyin buyurtma o'zgarsa ham tarix o'zgarmaydi).
    Ochiq smena (ended_at bo'sh) — kuryer hozir ishda; har kuryerda bittadan ortiq bo'lmaydi.
    """

    class EndReason(models.TextChoices):
        SELF = "self", "Kuryer o'zi tugatdi"
        MANAGER = "manager", "Menejer / admin to'xtatdi"
        SYSTEM = "system", "Tizim"

    courier = user_fk(related_name="shifts", verbose_name="Kuryer", null=False)
    branch = models.ForeignKey(Branch, on_delete=models.SET_NULL, null=True, blank=True, related_name="courier_shifts", verbose_name="Filial")
    started_at = models.DateTimeField("Boshladi", db_index=True)
    ended_at = models.DateTimeField("Tugatdi", null=True, blank=True, db_index=True)
    end_reason = models.CharField("Kim tugatdi", max_length=10, choices=EndReason.choices, blank=True)
    delivered_count = models.PositiveIntegerField("Yetkazilgan buyurtmalar", default=0)
    revenue = models.DecimalField("Buyurtmalar summasi", max_digits=14, decimal_places=2, default=0)
    cash = models.DecimalField("Naqd", max_digits=14, decimal_places=2, default=0)
    card = models.DecimalField("Karta / Click", max_digits=14, decimal_places=2, default=0)
    fees = models.DecimalField("Yetkazish haqi", max_digits=14, decimal_places=2, default=0)
    tips = models.DecimalField("Choy puli", max_digits=14, decimal_places=2, default=0)

    class Meta:
        verbose_name = "Kuryer smenasi"
        verbose_name_plural = "Kuryer smenalari"
        ordering = ("-started_at",)
        constraints = [
            models.UniqueConstraint(fields=["courier"], condition=models.Q(ended_at__isnull=True), name="uniq_open_courier_shift"),
        ]

    def __str__(self):
        return f"{self.courier_id}: {self.started_at:%d.%m.%Y %H:%M}"

    @property
    def is_open(self) -> bool:
        return self.ended_at is None

    @property
    def earned(self):
        """Kuryer daromadi: yetkazish haqi + choy puli."""
        return self.fees + self.tips

    def duration(self, now=None) -> timedelta:
        return (self.ended_at or now or timezone.now()) - self.started_at

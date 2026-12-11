from datetime import datetime, time

from django.conf import settings
from django.core.validators import MaxValueValidator
from django.db import models
from django.utils import timezone


class TimeStampedModel(models.Model):
    """Barcha modellar uchun yaratilgan/yangilangan vaqt."""

    created_at = models.DateTimeField("Yaratilgan", auto_now_add=True)
    updated_at = models.DateTimeField("Yangilangan", auto_now=True)

    class Meta:
        abstract = True


class SiteSettings(models.Model):
    """Pitseriyaning umumiy sozlamalari. Bazada faqat bitta yozuv bo'ladi (singleton)."""

    name = models.CharField("Nomi", max_length=100, default="PizzaShop")
    phone = models.CharField("Telefon", max_length=20, default="+998 90 000 00 00")
    address = models.CharField("Manzil", max_length=255, blank=True)

    # Ish vaqti — saytdagi "Ochiq: 10:00 - 23:00" yozuvi shundan olinadi.
    # Agar closing_time < opening_time bo'lsa, tungi ish (masalan 18:00 - 03:00) deb hisoblanadi.
    opening_time = models.TimeField("Ochilish vaqti", default=time(10, 0))
    closing_time = models.TimeField("Yopilish vaqti", default=time(23, 0))
    accept_orders = models.BooleanField(
        "Buyurtma qabul qilinsin", default=True,
        help_text="O'chirilsa, ish vaqtidan qat'i nazar buyurtma qabul qilinmaydi.",
    )

    # Yetkazib berish masofasini hisoblash uchun oshxona koordinatalari
    restaurant_lat = models.DecimalField("Oshxona kengligi (lat)", max_digits=9, decimal_places=6, default=41.311081)
    restaurant_lng = models.DecimalField("Oshxona uzunligi (lng)", max_digits=9, decimal_places=6, default=69.240562)
    max_delivery_distance_km = models.DecimalField("Maks. yetkazish masofasi (km)", max_digits=5, decimal_places=1, default=15)
    free_delivery_from = models.DecimalField(
        "Shu summadan bepul yetkazish", max_digits=12, decimal_places=2, default=0,
        help_text="0 — bepul yetkazish yo'q.",
    )
    min_order_amount = models.DecimalField("Minimal buyurtma summasi", max_digits=12, decimal_places=2, default=0)

    # Buyurtma turlari: olib ketish chegirmasi va zaldagi stollar
    takeaway_discount_percent = models.PositiveSmallIntegerField(
        "Olib ketish chegirmasi (%)", default=10, validators=[MaxValueValidator(100)],
        help_text="Mijoz «Olib ketish»ni tanlasa, taomlar summasidan avtomatik chegiriladi.",
    )
    table_count = models.PositiveSmallIntegerField(
        "Zaldagi stollar soni", default=12, help_text="«Dasturxon band qilish»da 1 dan shu songacha stol tanlanadi."
    )

    # Hero bo'limidagi "Cooking process" videosi
    cooking_video = models.FileField("Cooking process videosi (MP4)", upload_to="video/", blank=True)
    cooking_video_poster = models.ImageField("Video muqovasi", upload_to="video/", blank=True)

    # Keshbek / bonus tizimi
    cashback_percent = models.PositiveSmallIntegerField(
        "Keshbek (%)", default=5, validators=[MaxValueValidator(100)],
        help_text="Yetkazilgan buyurtma summasidan bonus sifatida qaytariladigan foiz.",
    )
    birthday_discount_percent = models.PositiveSmallIntegerField(
        "Tug'ilgan kun chegirmasi (%)", default=15, validators=[MaxValueValidator(90)],
        help_text="Mijozning tug'ilgan kunida (± kunlar oralig'ida) avtomatik chegirma. 0 — o'chirilgan.",
    )
    birthday_window_days = models.PositiveSmallIntegerField(
        "Tug'ilgan kun oralig'i (± kun)", default=3, validators=[MaxValueValidator(15)],
    )
    loyalty_every_orders = models.PositiveSmallIntegerField(
        "Har N-buyurtmada bepul pitsa", default=5, validators=[MaxValueValidator(100)],
        help_text="Yetkazilgan buyurtmalar soni shunga yetganda bitta o'rtacha (28 sm) pitsa bepul. 0 — o'chirilgan.",
    )
    promo_2plus1_enabled = models.BooleanField(
        "Aksiya 2+1", default=False, help_text="Har 3 ta pitsadan eng arzoni bepul (boshqa avtomatik chegirmalar bilan qo'shilmaydi).",
    )
    happy_hours_enabled = models.BooleanField(
        "Baxtli soatlar yoqilgan", default=True, help_text="Umumiy kalit: o'chirilsa hech bir Baxtli soat ishlamaydi.",
    )
    preorder_days_ahead = models.PositiveSmallIntegerField(
        "Oldindan buyurtma (necha kun oldin)", default=2, validators=[MaxValueValidator(14)],
    )
    max_bonus_payment_percent = models.PositiveSmallIntegerField(
        "Bonus bilan to'lash chegarasi (%)", default=50, validators=[MaxValueValidator(100)],
        help_text="Buyurtma summasining qancha qismini bonus bilan to'lash mumkin.",
    )
    referral_bonus = models.DecimalField(
        "Do'stni taklif qilish bonusi (so'm)", max_digits=12, decimal_places=2, default=15000,
        help_text="Taklif qilingan do'stning birinchi buyurtmasi yetkazilganda IKKALASIGA shuncha keshbek. 0 — o'chirilgan.",
    )

    class Meta:
        verbose_name = "Sayt sozlamalari"
        verbose_name_plural = "Sayt sozlamalari"

    def __str__(self):
        return "Sayt sozlamalari"

    def save(self, *args, **kwargs):
        self.pk = 1  # har doim bitta yozuv
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        pass  # singletonni o'chirib bo'lmaydi

    @classmethod
    def load(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj

    def is_open(self, at: datetime | None = None) -> bool:
        """Berilgan vaqtda (default — hozir, Toshkent vaqti) pitseriya ochiqmi."""
        if not self.accept_orders:
            return False
        now = timezone.localtime(at).time() if at else timezone.localtime().time()
        if self.opening_time == self.closing_time:
            return True  # 24/7 (masalan 00:00 – 00:00) — Branch.is_open bilan bir xil qoida
        if self.opening_time < self.closing_time:
            return self.opening_time <= now < self.closing_time
        # Yarim tundan o'tadigan ish vaqti
        return now >= self.opening_time or now < self.closing_time

    @property
    def working_hours_display(self) -> str:
        if self.opening_time == self.closing_time:
            return "24/7"
        return f"{self.opening_time:%H:%M} - {self.closing_time:%H:%M}"


class Event(TimeStampedModel):
    """Saytdagi "Events" bo'limi kartochkalari (aksiyalar, tadbirlar)."""

    title = models.CharField("Sarlavha", max_length=120)
    slug = models.SlugField(unique=True)
    short_text = models.CharField("Qisqa matn", max_length=255, blank=True)
    description = models.TextField("To'liq tavsif", blank=True)
    image = models.ImageField("Rasm", upload_to="events/")
    starts_at = models.DateTimeField("Boshlanishi", null=True, blank=True)
    ends_at = models.DateTimeField("Tugashi", null=True, blank=True)
    is_active = models.BooleanField("Faol", default=True)
    accepts_requests = models.BooleanField("Ariza formasi", default=True, help_text="\"More\" oynasida ism/telefon formasi.")
    sort_order = models.PositiveSmallIntegerField("Tartib", default=0)

    class Meta:
        verbose_name = "Tadbir / aksiya"
        verbose_name_plural = "Tadbirlar / aksiyalar"
        ordering = ("sort_order", "-created_at")

    def __str__(self):
        return self.title


class EventRequest(models.Model):
    """Saytdagi tadbir formasidan kelgan ariza ("Free coffee for 3 pizza" va h.k.). Telegram admin guruhiga ham boradi."""

    event = models.ForeignKey(Event, on_delete=models.CASCADE, related_name="requests", verbose_name="Tadbir")
    name = models.CharField("Ism", max_length=100)
    phone = models.CharField("Telefon", max_length=20)
    people = models.PositiveSmallIntegerField("Necha kishi", default=1)
    comment = models.CharField("Izoh", max_length=500, blank=True)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.DO_NOTHING, db_constraint=False, null=True, blank=True, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Tadbirga ariza"
        verbose_name_plural = "Tadbirlarga arizalar"
        ordering = ("-created_at",)

    def __str__(self):
        return f"{self.event} — {self.name} {self.phone}"


class LegalPage(models.Model):
    """
    Huquqiy hujjatlar: Ommaviy oferta (/oferta/) va Maxfiylik siyosati (/maxfiylik/). 3 tilda, admin panelda tahrirlanadi.
    Matn o'zgarsa — `version` ni oshiring: mijoz keyingi buyurtmasida yangi versiyaga rozi bo'ladi (User.terms_version).
    Matn formati: bo'sh qator — yangi xatboshi; "## " bilan boshlangan qator — sarlavha; "- " — ro'yxat bandi.
    """

    class Kind(models.TextChoices):
        OFFER = "offer", "Ommaviy oferta"
        PRIVACY = "privacy", "Maxfiylik siyosati"

    kind = models.CharField("Hujjat", max_length=10, choices=Kind.choices, unique=True)
    title = models.CharField("Sarlavha", max_length=200)
    body = models.TextField(
        "Matn", help_text="Bo'sh qator — yangi xatboshi; '## Sarlavha' — bo'lim sarlavhasi; '- ' — ro'yxat bandi.",
    )
    version = models.CharField("Versiya", max_length=20, default="1.0", help_text="Matn o'zgarsa oshiring: 1.0 → 1.1")
    updated_at = models.DateTimeField("Yangilangan", auto_now=True)

    class Meta:
        verbose_name = "Huquqiy hujjat"
        verbose_name_plural = "Huquqiy hujjatlar (oferta, maxfiylik)"
        ordering = ("kind",)

    def __str__(self):
        return f"{self.get_kind_display()} v{self.version}"

    @classmethod
    def current_version(cls) -> str:
        """Mijoz rozi bo'lgan hujjatlar to'plami, masalan "offer:1.0;privacy:1.1"."""
        return ";".join(f"{k}:{v}" for k, v in cls.objects.order_by("kind").values_list("kind", "version"))

import uuid
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models, transaction
from django.db.models import F
from django.utils import timezone

from apps.accounts.models import phone_validator, user_fk
from apps.core.models import TimeStampedModel

ZERO = Decimal("0")


class DeliveryZone(models.Model):
    """
    Yetkazib berish hududi (tuman / mahalla): xaritada chizilgan ko'pburchak va shu hudud narxi.
    Hech bo'lmasa bitta faol zona bo'lsa — yetkazish faqat zonalar ichida, narx zonadan olinadi.
    Zona yo'q bo'lsa — eski usul: masofaga qarab DeliveryTariff.
    """

    name = models.CharField("Nomi", max_length=80, help_text="Masalan: Chilonzor, Yunusobod")
    # [[lat, lng], [lat, lng], ...] — kamida 3 nuqta
    polygon = models.JSONField("Chegara (koordinatalar)", default=list)
    price = models.DecimalField("Yetkazish narxi", max_digits=12, decimal_places=2)
    free_from = models.DecimalField(
        "Bepul yetkazish (dan yuqori)", max_digits=12, decimal_places=2, null=True, blank=True,
        help_text="Bo'sh — umumiy sozlama (Sayt sozlamalari → bepul yetkazish) ishlatiladi.",
    )
    estimated_minutes = models.PositiveSmallIntegerField("Taxminiy vaqt (daq.)", default=40)
    color = models.CharField("Xaritadagi rangi", max_length=7, default="#FF8A00")
    is_active = models.BooleanField("Faol", default=True)
    sort_order = models.PositiveSmallIntegerField("Tartib", default=0)

    class Meta:
        verbose_name = "Yetkazish zonasi"
        verbose_name_plural = "Yetkazish zonalari"
        ordering = ("sort_order", "name")

    def __str__(self):
        return f"{self.name} — {self.price:.0f}"

    def contains(self, lat, lng) -> bool:
        """Nuqta ko'pburchak ichidami (ray casting)."""
        pts = self.polygon or []
        if len(pts) < 3:
            return False
        x, y = float(lng), float(lat)
        inside = False
        j = len(pts) - 1
        for i in range(len(pts)):
            yi, xi = float(pts[i][0]), float(pts[i][1])
            yj, xj = float(pts[j][0]), float(pts[j][1])
            if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
                inside = not inside
            j = i
        return inside

    @classmethod
    def find(cls, lat, lng):
        return next((z for z in cls.objects.filter(is_active=True) if z.contains(lat, lng)), None)

    def to_public(self) -> dict:
        return {
            "id": self.pk, "name": self.name, "polygon": self.polygon, "price": float(self.price),
            "freeFrom": float(self.free_from) if self.free_from is not None else None,
            "minutes": self.estimated_minutes, "color": self.color,
        }


class DeliveryTariff(models.Model):
    """
    Masofaga qarab yetkazib berish narxi.
    Masalan: 0–3 km = 10 000, 3–7 km = 15 000, 7–15 km = 25 000.
    Buyurtma masofasi `max_distance_km` dan kichik yoki teng bo'lgan eng birinchi tarif tanlanadi.
    """

    max_distance_km = models.DecimalField("Gacha (km)", max_digits=5, decimal_places=1, unique=True)
    price = models.DecimalField("Narxi", max_digits=12, decimal_places=2)
    estimated_minutes = models.PositiveSmallIntegerField("Taxminiy vaqt (daq.)", default=30)
    is_active = models.BooleanField("Faol", default=True)

    class Meta:
        verbose_name = "Yetkazish tarifi"
        verbose_name_plural = "Yetkazish tariflari"
        ordering = ("max_distance_km",)

    def __str__(self):
        return f"{self.max_distance_km} km gacha — {self.price}"

    @classmethod
    def for_distance(cls, distance_km: Decimal):
        return cls.objects.filter(is_active=True, max_distance_km__gte=distance_km).order_by("max_distance_km").first()


class PromoCode(TimeStampedModel):
    class DiscountType(models.TextChoices):
        PERCENT = "percent", "Foiz (%)"
        FIXED = "fixed", "Qat'iy summa"
        FREE_DELIVERY = "free_delivery", "Bepul yetkazish"

    code = models.CharField("Promokod", max_length=30, unique=True, help_text="Avtomatik katta harfga o'tkaziladi.")
    description = models.CharField("Tavsif", max_length=255, blank=True)
    discount_type = models.CharField("Chegirma turi", max_length=15, choices=DiscountType.choices, default=DiscountType.PERCENT)
    value = models.DecimalField("Qiymati", max_digits=12, decimal_places=2, default=0, help_text="Foiz yoki summa.")
    max_discount = models.DecimalField(
        "Maks. chegirma summasi", max_digits=12, decimal_places=2, null=True, blank=True,
        help_text="Foizli chegirma uchun yuqori chegara.",
    )
    min_order_amount = models.DecimalField("Minimal buyurtma", max_digits=12, decimal_places=2, default=0)
    usage_limit = models.PositiveIntegerField("Umumiy limit", null=True, blank=True, help_text="Bo'sh — cheklanmagan.")
    per_user_limit = models.PositiveIntegerField("Bitta mijoz uchun limit", default=1)
    used_count = models.PositiveIntegerField("Ishlatilgan", default=0, editable=False)
    first_order_only = models.BooleanField("Faqat birinchi buyurtma uchun", default=False)
    valid_from = models.DateTimeField("Boshlanishi", default=timezone.now)
    valid_until = models.DateTimeField("Tugashi", null=True, blank=True)
    is_active = models.BooleanField("Faol", default=True)

    class Meta:
        verbose_name = "Promokod"
        verbose_name_plural = "Promokodlar"
        ordering = ("-created_at",)

    def __str__(self):
        return self.code

    def save(self, *args, **kwargs):
        self.code = self.code.strip().upper()
        super().save(*args, **kwargs)

    def validate_for(self, user, subtotal: Decimal) -> str | None:
        """Promokodni tekshiradi. Xato bo'lsa — xabar matni, hammasi joyida bo'lsa — None."""
        now = timezone.now()
        if not self.is_active or now < self.valid_from or (self.valid_until and now > self.valid_until):
            return "Promokod faol emas yoki muddati tugagan."
        if self.usage_limit is not None and self.used_count >= self.usage_limit:
            return "Promokod limiti tugagan."
        if subtotal < self.min_order_amount:
            return f"Promokod {self.min_order_amount:.0f} so'mdan ortiq buyurtmalar uchun."
        if user is not None and user.is_authenticated:
            user_orders = Order.objects.filter(user=user).exclude(status=Order.Status.CANCELLED)
            if user_orders.filter(promo_code=self).count() >= self.per_user_limit:
                return "Siz bu promokoddan allaqachon foydalangansiz."
            if self.first_order_only and user_orders.exists():
                return "Promokod faqat birinchi buyurtma uchun."
        else:
            # Mehmon uchun "bitta mijozga N marta" limitini tekshirib bo'lmaydi — login talab qilinadi.
            # (Bot foydalanuvchilari telefon orqali User ga bog'langani uchun ularga bu tegishli emas.)
            return "Promokoddan foydalanish uchun tizimga kiring."
        return None

    def calculate_discount(self, subtotal: Decimal) -> Decimal:
        """Taomlar summasiga nisbatan chegirma (FREE_DELIVERY uchun 0 — u yetkazishda hisoblanadi)."""
        if self.discount_type == self.DiscountType.PERCENT:
            discount = (subtotal * self.value / 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
            if self.max_discount is not None:
                discount = min(discount, self.max_discount)
        elif self.discount_type == self.DiscountType.FIXED:
            discount = self.value
        else:
            discount = ZERO
        return min(discount, subtotal)

    def mark_used(self):
        PromoCode.objects.filter(pk=self.pk).update(used_count=F("used_count") + 1)


class Order(TimeStampedModel):
    class Status(models.TextChoices):
        PENDING_PAYMENT = "pending_payment", "To'lov kutilmoqda"
        ACCEPTED = "accepted", "Qabul qilindi"
        COOKING = "cooking", "Tayyorlanmoqda"
        READY = "ready", "Tayyor"
        ON_THE_WAY = "on_the_way", "Yo'lda"
        DELIVERED = "delivered", "Yetkazildi"
        CANCELLED = "cancelled", "Bekor qilindi"

    # Jonli kuzatish (Live Status) uchun ketma-ketlik
    STATUS_FLOW = [Status.ACCEPTED, Status.COOKING, Status.READY, Status.ON_THE_WAY, Status.DELIVERED]
    # Olib ketish / stol: "Yo'lda" qadami yo'q — tayyor bo'lgach mijozning o'zi oladi
    PICKUP_FLOW = [Status.ACCEPTED, Status.COOKING, Status.READY, Status.DELIVERED]
    # Yakunlangan holatlar: bulardan boshqa holatga o'tib bo'lmaydi
    CLOSED_STATUSES = (Status.DELIVERED, Status.CANCELLED)
    # Holatlar tartibi (state machine): faqat oldinga yurish mumkin, orqaga qaytib bo'lmaydi.
    # "Bekor qilindi" — har qanday ochiq holatdan; yopilgan buyurtma qayta ochilmaydi.
    STATUS_RANK = {
        Status.PENDING_PAYMENT: 0, Status.ACCEPTED: 1, Status.COOKING: 2,
        Status.READY: 3, Status.ON_THE_WAY: 4, Status.DELIVERED: 5,
    }
    # Shu daqiqadan oshgan ochiq buyurtma panellarda qizil bilan ajratiladi
    OVERDUE_MINUTES = 60
    # Shu soatdan oshib ham yopilmagan buyurtma haqida menejerlar Telegram orqali ogohlantiriladi (run_scheduler)
    STALE_ALERT_HOURS = 3

    class Source(models.TextChoices):
        WEBSITE = "website", "Sayt"
        TELEGRAM_BOT = "bot", "Telegram bot"
        TELEGRAM_WEBAPP = "webapp", "Telegram Web App"

    class DeliveryType(models.TextChoices):
        DELIVERY = "delivery", "Yetkazib berish"
        PICKUP = "pickup", "Olib ketish"
        TABLE = "table", "Dasturxon band qilish"

    class PaymentMethod(models.TextChoices):
        CASH = "cash", "Naqd pul"
        CARD = "card", "Karta"
        CLICK = "click", "Click"
        PAYME = "payme", "Payme"

    class PaymentStatus(models.TextChoices):
        UNPAID = "unpaid", "To'lanmagan"
        PAID = "paid", "To'langan"
        REFUNDED = "refunded", "Qaytarilgan"

    # Buyurtmani kuzatish havolasi uchun (ID ni oshkor qilmaslik uchun)
    public_id = models.UUIDField("Ochiq ID", default=uuid.uuid4, unique=True, editable=False)

    user = user_fk(related_name="orders", verbose_name="Mijoz")
    source = models.CharField("Manba", max_length=10, choices=Source.choices, default=Source.WEBSITE)
    # Buyurtma qaysi filialga tushdi (yetkazishda — mijozga eng yaqin filial avtomatik)
    branch = models.ForeignKey(
        "branches.Branch", on_delete=models.PROTECT, null=True, blank=True, related_name="orders", verbose_name="Filial"
    )
    status = models.CharField("Holati", max_length=20, choices=Status.choices, default=Status.ACCEPTED, db_index=True)

    # Mijoz ma'lumotlari (mehmon buyurtmasi ham bo'lishi mumkin)
    customer_name = models.CharField("Ism", max_length=100)
    phone = models.CharField("Telefon", max_length=13, validators=[phone_validator])
    telegram_chat_id = models.BigIntegerField(
        "Telegram chat ID", null=True, blank=True, help_text="Holat o'zgarganda bot shu chatga xabar yuboradi."
    )

    # Yetkazib berish
    delivery_type = models.CharField("Yetkazish turi", max_length=10, choices=DeliveryType.choices, default=DeliveryType.DELIVERY)
    address_text = models.CharField("Manzil", max_length=255, blank=True)
    latitude = models.DecimalField("Kenglik", max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField("Uzunlik", max_digits=9, decimal_places=6, null=True, blank=True)
    address_details = models.CharField("Podyezd / qavat / xonadon", max_length=100, blank=True)
    distance_km = models.DecimalField("Masofa (km)", max_digits=5, decimal_places=2, null=True, blank=True)
    comment = models.TextField("Izoh", blank=True)

    # Dasturxon band qilish (delivery_type = table)
    table_number = models.PositiveSmallIntegerField("Stol raqami", null=True, blank=True)
    guests_count = models.PositiveSmallIntegerField("Mehmonlar soni", null=True, blank=True)
    scheduled_at = models.DateTimeField("Kelish vaqti", null=True, blank=True)

    courier = user_fk(related_name="deliveries", verbose_name="Kuryer", limit_choices_to={"role": "courier"})
    picked_up_at = models.DateTimeField("Kuryer olib ketdi", null=True, blank=True)
    arrived_at = models.DateTimeField("Kuryer manzilga yetib keldi", null=True, blank=True)
    courier_tip = models.DecimalField("Choychaqa", max_digits=12, decimal_places=2, default=0)
    # Kuryer buyurtmani qabul qiladimi: biriktirilgach COURIER_ACCEPT_TIMEOUT_MINUTES ichida "Qabul qilaman" bosmasa —
    # buyurtma keyingi bo'sh kuryerga o'tadi (rad etgan / javob bermagan kuryerlar declined_couriers da)
    courier_assigned_at = models.DateTimeField("Kuryerga biriktirildi", null=True, blank=True)
    courier_accepted_at = models.DateTimeField("Kuryer qabul qildi", null=True, blank=True)
    declined_couriers = models.JSONField("Rad etgan kuryerlar", default=list, blank=True, editable=False)
    # Yetkazish kodi: mijoz kuzatish sahifasida / botda ko'radi, kuryer topshirishda kiritadi
    delivery_code = models.CharField("Yetkazish kodi", max_length=4, blank=True, editable=False)
    delivery_code_attempts = models.PositiveSmallIntegerField("Kod urinishlari", default=0, editable=False)
    # Kuryerga yuborilgan Telegram xabarlari [[chat_id, message_id, "card"|"loc"]] — buyurtma yopilgach tozalanadi
    courier_messages = models.JSONField("Kuryer xabarlari", default=list, blank=True, editable=False)
    stock_deducted = models.BooleanField("Masalliqlar hisobdan chiqarildi", default=False, editable=False)

    # Summalar (hammasi so'mda). Buyurtma yaratilganda hisoblanib, qotirib qo'yiladi.
    subtotal = models.DecimalField("Taomlar summasi", max_digits=12, decimal_places=2, default=0)
    delivery_price = models.DecimalField("Yetkazish narxi", max_digits=12, decimal_places=2, default=0)
    promo_code = models.ForeignKey(
        PromoCode, on_delete=models.SET_NULL, null=True, blank=True, related_name="orders", verbose_name="Promokod"
    )
    discount = models.DecimalField("Promokod chegirmasi", max_digits=12, decimal_places=2, default=0)
    # Olib ketish yoki "Baxtli soatlar" chegirmasi (ikkalasidan eng kattasi)
    auto_discount = models.DecimalField("Avtomatik chegirma", max_digits=12, decimal_places=2, default=0)
    auto_discount_note = models.CharField("Avtomatik chegirma sababi", max_length=120, blank=True)
    bonus_used = models.DecimalField("Bonus bilan to'landi", max_digits=12, decimal_places=2, default=0)
    total = models.DecimalField("Jami to'lov", max_digits=12, decimal_places=2, default=0)
    bonus_earned = models.DecimalField("Yig'ilgan keshbek", max_digits=12, decimal_places=2, default=0)

    # To'lov
    payment_method = models.CharField("To'lov usuli", max_length=10, choices=PaymentMethod.choices, default=PaymentMethod.CASH)
    payment_status = models.CharField("To'lov holati", max_length=10, choices=PaymentStatus.choices, default=PaymentStatus.UNPAID)
    # Karta / Click: mijoz "To'ladim" bosgan vaqt va to'lovni tasdiqlagan xodim
    payment_claimed_at = models.DateTimeField("Mijoz to'laganini bildirdi", null=True, blank=True)
    # Osilib qolgan buyurtma haqida menejerlar ogohlantirilgan vaqt (har buyurtma — bir marta; alert_stale_orders)
    stale_alerted_at = models.DateTimeField("Kechikish haqida ogohlantirildi", null=True, blank=True, editable=False)
    payment_confirmed_by = user_fk(related_name="+", verbose_name="To'lovni tasdiqladi")
    # Naqd: kuryer yig'gan pul kassaga topshirilganmi (Menejer qabul qiladi)
    cash_handed_over = models.BooleanField("Naqd pul kassaga topshirildi", default=False, db_index=True)
    cash_handed_over_at = models.DateTimeField("Kassaga topshirilgan vaqt", null=True, blank=True)
    cash_received_by = user_fk(related_name="+", verbose_name="Kassaga qabul qildi")

    # Admin guruhidagi xabar ID si (holat o'zgarganda xabarni tahrirlash uchun)
    admin_message_id = models.BigIntegerField(null=True, blank=True, editable=False)

    class Meta:
        verbose_name = "Buyurtma"
        verbose_name_plural = "Buyurtmalar"
        ordering = ("-created_at",)
        indexes = [models.Index(fields=["status", "-created_at"])]

    def __str__(self):
        return f"Buyurtma #{self.pk}"

    # ---- Hisob-kitob ----
    def save(self, *args, **kwargs):
        if self._state.adding and self.delivery_type == self.DeliveryType.DELIVERY and not self.delivery_code:
            import secrets

            # Mijoz kuryerga aytadigan kod: buyurtma haqiqatan qo'liga tegmaguncha "Yetkazildi" bosib bo'lmaydi
            self.delivery_code = f"{secrets.randbelow(10000):04d}"
        super().save(*args, **kwargs)

    def recalculate_totals(self):
        """subtotal va total ni qayta hisoblaydi (saqlamaydi)."""
        self.subtotal = sum((item.line_total for item in self.items.all()), ZERO)
        self.total = max(self.subtotal + self.delivery_price - self.auto_discount - self.discount - self.bonus_used, ZERO)

    # ---- Holat ----
    @property
    def status_step(self) -> int:
        """Progress-bar uchun: 0..4 (bekor qilingan / to'lov kutilayotgan — 0)."""
        try:
            return self.status_flow.index(self.status) + 1
        except ValueError:
            return 0

    @property
    def status_flow(self) -> list:
        return self.STATUS_FLOW if self.delivery_type == self.DeliveryType.DELIVERY else self.PICKUP_FLOW

    @property
    def map_links(self) -> dict | None:
        """Kuryer va menejer uchun xarita havolalari (koordinata bo'lsa)."""
        if self.latitude is None or self.longitude is None:
            if not self.address_text:
                return None
            # Koordinata yo'q (masalan, manzil qo'lda yozilgan) — xaritada matn bo'yicha qidiruv
            from urllib.parse import quote

            q = quote(self.address_text)
            return {
                "yandex": f"https://yandex.uz/maps/?text={q}",
                "google": f"https://www.google.com/maps/search/?api=1&query={q}",
                "yandex_route": f"https://yandex.uz/maps/?text={q}",
                "google_route": f"https://www.google.com/maps/dir/?api=1&destination={q}&travelmode=driving",
            }
        lat, lng = self.latitude, self.longitude
        return {
            "yandex": f"https://yandex.uz/maps/?pt={lng},{lat}&z=17&l=map",
            "google": f"https://www.google.com/maps/search/?api=1&query={lat},{lng}",
            # Yo'nalish: kuryerning hozirgi joyidan mijozgacha
            "yandex_route": f"https://yandex.uz/maps/?rtext=~{lat},{lng}&rtt=auto",
            "google_route": f"https://www.google.com/maps/dir/?api=1&destination={lat},{lng}&travelmode=driving",
        }

    @property
    def is_cash(self) -> bool:
        return self.payment_method == self.PaymentMethod.CASH

    @property
    def is_active(self) -> bool:
        return self.status not in (self.Status.DELIVERED, self.Status.CANCELLED)

    def can_move_to(self, new_status: str, current: str | None = None) -> bool:
        """
        Holat o'tishiga ruxsat bormi (state machine). Faqat oldinga: Qabul qilindi → Tayyorlanmoqda → Tayyor →
        (Yo'lda) → Yetkazildi; qadam tashlab o'tish mumkin (masalan, kuryer "Oldim" — Tayyorlanmoqda → Tayyor),
        orqaga — yo'q. Olib ketish / stol buyurtmasida "Yo'lda" bo'lmaydi. Bekor qilish — istalgan ochiq holatdan.
        """
        current = current or self.status
        if current in self.CLOSED_STATUSES or new_status == current:
            return False
        if new_status == self.Status.CANCELLED:
            return True
        if new_status not in self.status_flow or current not in self.STATUS_RANK:
            return False
        return self.STATUS_RANK[new_status] > self.STATUS_RANK[current]

    @property
    def next_status(self) -> str | None:
        """Keyingi mantiqiy holat (tugmalar uchun); yopilgan buyurtmada — None."""
        if self.status == self.Status.PENDING_PAYMENT:
            return self.Status.ACCEPTED
        flow = self.status_flow
        if self.status not in flow or self.status == flow[-1]:
            return None
        return flow[flow.index(self.status) + 1]

    @property
    def age_minutes(self) -> int:
        return max(0, int((timezone.now() - self.created_at).total_seconds() // 60)) if self.created_at else 0

    @property
    def is_overdue(self) -> bool:
        """Ochiq buyurtma OVERDUE_MINUTES dan beri yopilmagan — panelda qizil."""
        return self.is_active and self.age_minutes >= self.OVERDUE_MINUTES

    # Mijoz buyurtmani o'zi bekor qila oladigan holatlar: oshxona hali boshlamagan
    CUSTOMER_CANCELLABLE = (Status.PENDING_PAYMENT, Status.ACCEPTED)

    @property
    def customer_can_cancel(self) -> bool:
        """To'langan (karta/Click tasdiqlangan) buyurtma — pulni qaytarish operator orqali, o'zi bekor qilolmaydi."""
        return (
            self.status in self.CUSTOMER_CANCELLABLE
            and self.payment_status != self.PaymentStatus.PAID
            and not self.payment_claimed_at  # "To'ladim" bosilgan — pul tekshirilmoqda, faqat operator orqali
        )

    def set_status(self, new_status: str, changed_by=None, note: str = ""):
        """
        Holatni o'zgartiradi va tarixga yozadi.
        Tranzaksiya yakunlangach mijozga botdan xabar boradi va admin guruhidagi xabar yangilanadi
        (apps.notifications.telegram.notify_status_change) — qayerdan o'zgartirilganidan qat'i nazar:
        Telegram guruhi, menejer paneli yoki Django admin.

        Qaytaradi: True — holat o'zgardi; False — o'zgarmadi (allaqachon shu holatda, buyurtma yopilgan yoki
        o'tish taqiqlangan — holat orqaga qaytmaydi, qarang: can_move_to).
        Yopilgan (Yetkazildi / Bekor qilindi) buyurtma qayta ochilmaydi: aks holda bekor qilishda qaytarilgan bonus
        qayta yechilmay qolardi. Qator qulflanadi — ikki xodim bir vaqtda bosganda pul amallari ikki marta bajarilmaydi.
        """
        if new_status == self.status:
            return False
        with transaction.atomic():
            fresh = (
                type(self).objects.select_for_update()
                .only("status", "stock_deducted", "payment_status").get(pk=self.pk)
            )
            self.stock_deducted, self.payment_status = fresh.stock_deducted, fresh.payment_status
            # Yopilgan buyurtma qayta ochilmaydi, holat orqaga qaytmaydi (can_move_to)
            if not self.can_move_to(new_status, current=fresh.status):
                self.status = fresh.status
                return False
            old_status = fresh.status
            self.status = new_status
            self.save(update_fields=["status", "updated_at"])
            OrderStatusHistory.objects.create(
                order=self, old_status=old_status, new_status=new_status, changed_by=changed_by, note=note
            )
            self._apply_status_effects(new_status)
            # Xodim harakati → Audit Log (kim buyurtmani bekor qildi / holatini o'zgartirdi)
            if changed_by is not None and getattr(changed_by, "is_employee", False):
                from apps.audit.models import AuditLog
                from apps.audit.services import log_action

                action = AuditLog.Action.CANCEL if new_status == self.Status.CANCELLED else AuditLog.Action.STATUS_CHANGE
                log_action(action, self, changes={"status": [old_status, new_status]}, note=note, actor=changed_by)

            # Kuryer taqsimlash: to'lov tasdiqlangan / qabul qilingan yetkazish → eng yaqin bo'sh kuryer;
            # buyurtma yopildi → kuryer bo'shadi, filialda kutib turganlar unga beriladi
            from apps.branches.services import assign_waiting, auto_assign

            if new_status in (self.Status.ACCEPTED, self.Status.COOKING, self.Status.READY) and not self.courier_id:
                auto_assign(self)
            elif new_status in self.CLOSED_STATUSES and self.courier_id and self.branch_id:
                branch_id = self.branch_id
                transaction.on_commit(lambda: assign_waiting(branch_id))

            from apps.notifications.push import notify_order_status
            from apps.notifications.telegram import notify_status_change

            from apps.dashboard.realtime import order_event

            order_event(self, "status")  # Oshxona / Menejer / Kuryer panellari — WebSocket
            order_id = self.pk
            transaction.on_commit(lambda: notify_status_change(order_id))
            transaction.on_commit(lambda: notify_order_status(order_id))  # PWA push (VAPID kalitlari bo'lsa)
        return True

    def _apply_status_effects(self, new_status: str):
        """
        Holatga bog'liq pul amallari (set_status ichida, o'sha tranzaksiyada). Har biri faqat bir marta bajariladi:
          - Yetkazildi: keshbek yig'iladi (SiteSettings.cashback_percent × to'langan summa), naqd to'lov — "To'langan";
          - Bekor qilindi: mijoz shu buyurtmaga sarflagan bonus ballari qaytariladi.
        """
        from apps.accounts.models import BonusTransaction
        from apps.core.models import SiteSettings

        # Oshxona tayyorlashni boshladi (yoki shu qadamni sakrab o'tdi) → masalliqlar qoldiqdan ayriladi
        if new_status in (self.Status.COOKING, self.Status.READY, self.Status.ON_THE_WAY, self.Status.DELIVERED)                 and not self.stock_deducted:
            from apps.catalog.inventory import deduct_for_order

            deduct_for_order(self)

        if new_status == self.Status.DELIVERED:
            if self.payment_method == self.PaymentMethod.CASH and self.payment_status == self.PaymentStatus.UNPAID:
                self.payment_status = self.PaymentStatus.PAID
                self.save(update_fields=["payment_status", "updated_at"])
            percent = SiteSettings.load().cashback_percent
            already = self.bonus_transactions.filter(type=BonusTransaction.Type.EARN).exists()
            if self.user_id and percent and not already:
                amount = (self.total * percent / 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
                if amount > 0:
                    BonusTransaction.apply(
                        self.user, amount, BonusTransaction.Type.EARN, order=self, comment=f"Keshbek {percent}%: buyurtma #{self.pk}"
                    )
                    self.bonus_earned = amount
                    self.save(update_fields=["bonus_earned", "updated_at"])
            # "Do'stingni taklif qil": do'stning birinchi yetkazilgan buyurtmasi — ikkalasiga bonus
            from .referral import reward_referral

            reward_referral(self)

        elif new_status == self.Status.CANCELLED:
            # Bekor qilingan buyurtma promokodning umumiy limitini band qilmaydi (per_user tekshiruvi ham bekorlarni sanamaydi).
            # Yopilgan buyurtma qayta ochilmagani uchun bu faqat bir marta bajariladi.
            if self.promo_code_id:
                PromoCode.objects.filter(pk=self.promo_code_id, used_count__gt=0).update(used_count=F("used_count") - 1)
            already =self.bonus_transactions.filter(type=BonusTransaction.Type.REFUND).exists()
            if self.user_id and self.bonus_used > 0 and not already:
                BonusTransaction.apply(
                    self.user, self.bonus_used, BonusTransaction.Type.REFUND, order=self, comment=f"Bekor qilingan buyurtma #{self.pk}"
                )


class OrderItem(models.Model):
    """
    Buyurtmadagi taom. Nom va narxlar buyurtma paytidagi holatida saqlanadi (snapshot),
    keyinchalik menyuda narx o'zgarsa ham eski buyurtmalar o'zgarmaydi.
    """

    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="items", verbose_name="Buyurtma")
    product = models.ForeignKey(
        "catalog.Product", on_delete=models.SET_NULL, null=True, blank=True, related_name="+", verbose_name="Taom"
    )
    product_name = models.CharField("Taom nomi", max_length=100)
    size_label = models.CharField("O'lcham", max_length=30, blank=True)
    base_price = models.DecimalField("Asosiy narx", max_digits=12, decimal_places=2)
    # [{"id": 1, "name": "Extra cheese", "price": "9000.00"}, ...]
    extras = models.JSONField("Qo'shimcha masalliqlar", default=list, blank=True)
    extras_price = models.DecimalField("Masalliqlar narxi", max_digits=12, decimal_places=2, default=0)
    quantity = models.PositiveSmallIntegerField("Soni", default=1, validators=[MaxValueValidator(50)])
    # "Har 5-buyurtmada bepul pitsa" sovg'asi (narxi 0)
    is_gift = models.BooleanField("Sovg'a (bepul pitsa)", default=False)
    # Yarim-yarim pitsa: ikkinchi yarmi (birinchisi — product). Narx — ikkalasining qimmatrog'i.
    half_product = models.ForeignKey(
        "catalog.Product", on_delete=models.SET_NULL, null=True, blank=True, related_name="+", verbose_name="Ikkinchi yarmi"
    )
    dough = models.CharField("Xamir", max_length=10, blank=True, help_text="classic / thin (pitsalar uchun)")
    # Kombo tarkibi (oshxona uchun, buyurtma paytidagi holat): ["Pepperoni 28 sm", "2 × Cola 0.5 L"]
    components = models.JSONField("Tarkibi (kombo)", default=list, blank=True)

    class Meta:
        verbose_name = "Buyurtma tarkibi"
        verbose_name_plural = "Buyurtma tarkibi"

    def __str__(self):
        return f"{self.product_name} {self.size_label} × {self.quantity}"

    @property
    def unit_price(self) -> Decimal:
        return self.base_price + self.extras_price

    @property
    def line_total(self) -> Decimal:
        return self.unit_price * self.quantity

    DOUGH_LABELS = {"classic": "An'anaviy xamir", "thin": "Yupqa xamir"}

    @property
    def notes(self) -> list:
        """Oshxona uchun qo'shimcha: xamir turi va kombo tarkibi (["Yupqa xamir", "Pepperoni 28 sm", ...])."""
        out = []
        if self.dough and self.dough != "classic":
            out.append(self.DOUGH_LABELS.get(self.dough, self.dough))
        out += [str(c) for c in (self.components or [])]
        return out


class OrderStatusHistory(models.Model):
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="status_history", verbose_name="Buyurtma")
    old_status = models.CharField("Oldingi holat", max_length=20, choices=Order.Status.choices, blank=True)
    new_status = models.CharField("Yangi holat", max_length=20, choices=Order.Status.choices)
    changed_by = user_fk(related_name="+", verbose_name="Kim o'zgartirdi")
    note = models.CharField("Izoh", max_length=255, blank=True)
    created_at = models.DateTimeField("Vaqti", auto_now_add=True)

    class Meta:
        verbose_name = "Holat tarixi"
        verbose_name_plural = "Holat tarixi"
        ordering = ("created_at",)

    def __str__(self):
        return f"#{self.order_id}: {self.old_status} → {self.new_status}"


class OrderRating(models.Model):
    """
    Yetkazilgan buyurtmani baholash: umumiy baho (1–5), kuryer bahosi (yetkazishda), tez teglar va izoh.
    Past baho (≤ 3) — admin guruhiga darhol xabar (apps.orders.customer.rate_order_view).
    """

    # Tez teglar: kalit → (matn, ijobiymi)
    TAGS = {
        "tasty": ("Mazali", True),
        "hot": ("Issiq keldi", True),
        "fast": ("Tez yetkazildi", True),
        "polite": ("Xushmuomala kuryer", True),
        "cold": ("Sovuq keldi", False),
        "late": ("Kechikdi", False),
        "wrong": ("Buyurtma noto'g'ri", False),
        "rude": ("Kuryer qo'pol", False),
    }

    order = models.OneToOneField(Order, on_delete=models.CASCADE, related_name="rating", verbose_name="Buyurtma")
    user = user_fk(related_name="order_ratings", verbose_name="Mijoz")
    rating = models.PositiveSmallIntegerField("Buyurtma bahosi", validators=[MinValueValidator(1), MaxValueValidator(5)])
    courier = user_fk(related_name="courier_ratings", verbose_name="Kuryer")
    courier_rating = models.PositiveSmallIntegerField(
        "Kuryer bahosi", null=True, blank=True, validators=[MinValueValidator(1), MaxValueValidator(5)]
    )
    tags = models.JSONField("Teglar", default=list, blank=True)
    comment = models.TextField("Izoh", max_length=1000, blank=True)
    created_at = models.DateTimeField("Vaqti", auto_now_add=True, db_index=True)

    class Meta:
        verbose_name = "Buyurtma bahosi"
        verbose_name_plural = "Buyurtma baholari"
        ordering = ("-created_at",)

    def __str__(self):
        return f"#{self.order_id}: {self.rating}★"

    @property
    def tag_labels(self) -> list:
        return [self.TAGS[t][0] for t in self.tags if t in self.TAGS]


WEEKDAY_CHOICES = [(0, "Dushanba"), (1, "Seshanba"), (2, "Chorshanba"), (3, "Payshanba"), (4, "Juma"), (5, "Shanba"), (6, "Yakshanba")]


class HappyHour(TimeStampedModel):
    """
    "Baxtli soatlar": tanlangan kunlarda belgilangan soatlar oralig'ida avtomatik ishlaydigan chegirma.
    Faqat Super Admin va Menejer boshqaradi (/dashboard/promotions/), mijoz faqat natijani ko'radi.
    """

    title = models.CharField("Nomi", max_length=80, help_text="Masalan: Tushlik vaqti −20%")
    weekdays = models.JSONField("Hafta kunlari", default=list, blank=True, help_text="0 — dushanba … 6 — yakshanba. Bo'sh — har kuni.")
    start_time = models.TimeField("Boshlanish vaqti")
    end_time = models.TimeField("Tugash vaqti", help_text="Boshlanishdan kichik bo'lsa — yarim tundan o'tadi.")
    discount_percent = models.PositiveSmallIntegerField("Chegirma (%)", validators=[MinValueValidator(1), MaxValueValidator(90)])
    order_types = models.JSONField(
        "Buyurtma turlari", default=list, blank=True, help_text="delivery / pickup / table. Bo'sh — hammasiga."
    )
    starts_on = models.DateField("Amal qilish boshlanishi", null=True, blank=True)
    ends_on = models.DateField("Amal qilish tugashi", null=True, blank=True)
    is_active = models.BooleanField("Yoqilgan", default=True)
    branch = models.ForeignKey(
        "branches.Branch", on_delete=models.CASCADE, null=True, blank=True, related_name="happy_hours",
        verbose_name="Filial", help_text="Bo'sh — barcha filiallar (faqat Super Admin). Menejer faqat o'z filiali uchun yaratadi.",
    )
    created_by = user_fk(related_name="+", verbose_name="Kim yaratdi")

    class Meta:
        verbose_name = "Baxtli soatlar"
        verbose_name_plural = "Baxtli soatlar"
        ordering = ("start_time",)

    def __str__(self):
        return f"{self.title} ({self.start_time:%H:%M}–{self.end_time:%H:%M}, −{self.discount_percent}%)"

    @property
    def weekdays_display(self) -> str:
        if not self.weekdays or len(self.weekdays) == 7:
            return "Har kuni"
        names = dict(WEEKDAY_CHOICES)
        return ", ".join(names[d][:3] for d in sorted(self.weekdays))

    @property
    def order_types_display(self) -> str:
        labels = dict(Order.DeliveryType.choices)
        return ", ".join(labels.get(t, t) for t in self.order_types)

    def _day_ok(self, day) -> bool:
        if self.starts_on and day < self.starts_on:
            return False
        if self.ends_on and day > self.ends_on:
            return False
        return not self.weekdays or day.weekday() in self.weekdays

    def is_running(self, at=None, order_type: str | None = None) -> bool:
        """Berilgan paytda (default — hozir, Toshkent vaqti) chegirma ishlayaptimi."""
        if not self.is_active:
            return False
        if order_type and self.order_types and order_type not in self.order_types:
            return False
        now = timezone.localtime(at) if at else timezone.localtime()
        t, today = now.time(), now.date()
        if self.start_time <= self.end_time:
            return self.start_time <= t < self.end_time and self._day_ok(today)
        # Yarim tundan o'tadi (22:00–02:00): 22:00 dan keyin — bugungi kun, 02:00 gacha — kechagi kun hisoblanadi
        if t >= self.start_time:
            return self._day_ok(today)
        if t < self.end_time:
            return self._day_ok(today - timedelta(days=1))
        return False

    @classmethod
    def for_branch(cls, branch=None):
        """Filialda amal qiladiganlar: umumiy (filialsiz) + shu filialniki. branch=None — faqat umumiylar."""
        from django.db.models import Q

        qs = cls.objects.filter(is_active=True)
        return qs.filter(Q(branch__isnull=True) | Q(branch=branch)) if branch is not None else qs.filter(branch__isnull=True)

    @classmethod
    def best_for(cls, order_type: str | None = None, at=None, branch=None):
        """Hozir ishlayotganlar ichidan eng katta chegirma (yoki None). branch — buyurtma filiali."""
        running = [h for h in cls.for_branch(branch) if h.is_running(at, order_type)]
        return max(running, key=lambda h: h.discount_percent, default=None)

    def to_public(self) -> dict:
        """Mijoz brauzeriga (savatcha) beriladigan ma'lumot."""
        return {
            "id": self.pk,
            "title": self.title,
            "weekdays": self.weekdays,
            "start": f"{self.start_time:%H:%M}",
            "end": f"{self.end_time:%H:%M}",
            "percent": self.discount_percent,
            "orderTypes": self.order_types,
            "startsOn": self.starts_on.isoformat() if self.starts_on else None,
            "endsOn": self.ends_on.isoformat() if self.ends_on else None,
            "branchId": self.branch_id,
        }


class AbandonedCart(TimeStampedModel):
    """
    Mijozning shaxsiy savatchasi — har bir foydalanuvchiga bog'langan (brauzerda umumiy savatcha yo'q).
    Brauzer har o'zgarishda serverga yuboradi; mijoz qayta kirganda (istalgan qurilmada) shu yerdan yuklanadi.
    Hisobdan chiqilganda ekrandan yo'qoladi, lekin shu yerda saqlanib qoladi. Buyurtma berilsa — o'chiriladi.
    `updated_at` uzoq vaqt o'zgarmagan bo'lsa — "tashlab ketilgan" hisoblanadi va aksiya xabari yuborish mumkin.
    """

    user = user_fk(related_name="saved_cart", verbose_name="Mijoz", null=False, one_to_one=True)
    # [{"name": "Pepperoni", "size": "28 cm", "qty": 2}, ...] — faqat xabar matni uchun, narx bu yerda hisoblanmaydi
    items = models.JSONField("Taomlar", default=list)
    # Savatchani qayta tiklash uchun: [{"productId", "sizeId", "ingredientIds", "qty", "halfProductId", "dough"}, ...]
    lines = models.JSONField("Savatcha qatorlari", default=list, blank=True)
    total = models.DecimalField("Taxminiy summa", max_digits=12, decimal_places=2, default=0)
    reminded_at = models.DateTimeField("Eslatma yuborilgan", null=True, blank=True)

    class Meta:
        verbose_name = "Tashlab ketilgan savatcha"
        verbose_name_plural = "Tashlab ketilgan savatchalar"
        ordering = ("-updated_at",)

    def __str__(self):
        return f"{self.user} — {len(self.items)} ta taom"


class PromoBroadcast(TimeStampedModel):
    """Menejer / Super Admin yuborgan Telegram aksiya xabari va uning natijasi."""

    class Audience(models.TextChoices):
        ABANDONED = "abandoned", "Savatchasini tashlab ketganlar"
        REGULAR = "regular", "Doimiy mijozlar"
        ALL = "all", "Botga ulangan barcha mijozlar"
        TOP = "top100", "Top-100 mijozlar"

    audience = models.CharField("Kimga", max_length=10, choices=Audience.choices)
    message = models.TextField("Xabar matni", max_length=3500)
    min_orders = models.PositiveSmallIntegerField("Doimiy mijoz: kamida N ta buyurtma", default=3)
    abandoned_hours = models.PositiveSmallIntegerField("Tashlab ketilgan: kamida N soat oldin", default=2)
    created_by = user_fk(related_name="+", verbose_name="Kim yubordi")
    branch = models.ForeignKey(
        "branches.Branch", on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
        verbose_name="Filial", help_text="Bo'sh — barcha mijozlar (Super Admin). Menejer — faqat o'z filialidan buyurtma berganlar.",
    )
    recipients = models.PositiveIntegerField("Qabul qiluvchilar", default=0)
    sent = models.PositiveIntegerField("Yuborildi", default=0)
    failed = models.PositiveIntegerField("Xato", default=0)
    error = models.CharField("Xato matni", max_length=255, blank=True)
    finished_at = models.DateTimeField("Tugadi", null=True, blank=True)

    class Meta:
        verbose_name = "Telegram aksiya xabari"
        verbose_name_plural = "Telegram aksiya xabarlari"
        ordering = ("-created_at",)

    def __str__(self):
        return f"{self.get_audience_display()} — {self.created_at:%d.%m.%Y %H:%M}"


class PushSubscription(models.Model):
    """
    Brauzerning Web Push obunasi (PWA): buyurtma holati o'zgarganda telefon / kompyuterga bildirishnoma.
    Mehmon — aniq buyurtmaga (order) obuna bo'ladi; kirgan mijoz — o'zining barcha buyurtmalariga (user).
    Yuborish: apps/notifications/push.py. Brauzer obunani bekor qilsa (404/410) — qator o'chiriladi.
    """

    user = user_fk(related_name="push_subscriptions", verbose_name="Mijoz")
    order = models.ForeignKey(Order, on_delete=models.CASCADE, null=True, blank=True, related_name="push_subscriptions", verbose_name="Buyurtma")
    endpoint = models.URLField("Endpoint", max_length=600)
    p256dh = models.CharField(max_length=200)
    auth = models.CharField(max_length=100)
    language = models.CharField("Til", max_length=2, default="uz")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Push obuna"
        verbose_name_plural = "Push obunalar"
        indexes = [models.Index(fields=["endpoint"])]

    def __str__(self):
        return f"Push #{self.pk} ({'buyurtma #' + str(self.order_id) if self.order_id else self.user_id})"

    def as_webpush(self) -> dict:
        return {"endpoint": self.endpoint, "keys": {"p256dh": self.p256dh, "auth": self.auth}}


class OrderMessage(models.Model):
    """
    Mijoz ↔ kuryer yozishmasi (Telegram bot orqali relay chat: bot/handlers/chat.py).
    Bot xabarni ikkinchi tomonga yetkazadi, nusxasi shu yerda qoladi — nizoli holatda menejer ko'radi.
    Buyurtma yopilgach (yetkazildi / bekor qilindi) chat yopiladi.
    """

    class Sender(models.TextChoices):
        CUSTOMER = "customer", "Mijoz"
        COURIER = "courier", "Kuryer"

    class Kind(models.TextChoices):
        TEXT = "text", "Matn"
        LOCATION = "location", "Lokatsiya"
        MEDIA = "media", "Rasm / ovoz / fayl"

    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="messages", verbose_name="Buyurtma")
    sender = models.CharField("Kimdan", max_length=10, choices=Sender.choices)
    kind = models.CharField("Turi", max_length=10, choices=Kind.choices, default=Kind.TEXT)
    text = models.TextField("Matn", max_length=4000, blank=True)
    latitude = models.DecimalField("Kenglik", max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField("Uzunlik", max_digits=9, decimal_places=6, null=True, blank=True)
    delivered = models.BooleanField("Yetkazildi", default=True)
    created_at = models.DateTimeField("Vaqti", auto_now_add=True, db_index=True)

    class Meta:
        verbose_name = "Chat xabari"
        verbose_name_plural = "Mijoz ↔ kuryer chati"
        ordering = ("created_at", "pk")

    def __str__(self):
        return f"#{self.order_id} {self.get_sender_display()}: {self.text[:40] or self.get_kind_display()}"

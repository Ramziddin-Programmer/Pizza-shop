from django.db import models
from django.db.models import Q

from apps.core.models import TimeStampedModel


class Payment(TimeStampedModel):
    """
    Bitta to'lov urinishi (tranzaksiya). Bitta buyurtmada bir nechta urinish bo'lishi mumkin
    (masalan, birinchi Payme to'lovi bekor bo'lib, ikkinchisi muvaffaqiyatli o'tsa).

    Click (Prepare/Complete) va Payme (Merchant API: CreateTransaction, PerformTransaction,
    CancelTransaction...) protokollari uchun kerakli maydonlar shu yerda saqlanadi.
    """

    class Provider(models.TextChoices):
        CASH = "cash", "Naqd pul"
        CLICK = "click", "Click"
        PAYME = "payme", "Payme"

    class Status(models.TextChoices):
        PENDING = "pending", "Kutilmoqda"        # Payme state=1 / Click prepare
        PAID = "paid", "To'landi"                 # Payme state=2 / Click complete
        CANCELLED = "cancelled", "Bekor qilindi"  # Payme state=-1 yoki -2
        FAILED = "failed", "Xato"

    # Payme Merchant API holat kodlari
    class PaymeState(models.IntegerChoices):
        CREATED = 1, "Yaratildi"
        PERFORMED = 2, "Bajarildi"
        CANCELLED = -1, "Bajarilmasdan bekor qilindi"
        CANCELLED_AFTER_PERFORM = -2, "Bajarilgandan keyin bekor qilindi"

    order = models.ForeignKey("orders.Order", on_delete=models.PROTECT, related_name="payments", verbose_name="Buyurtma")
    provider = models.CharField("Tizim", max_length=10, choices=Provider.choices)
    amount = models.DecimalField("Summa (so'm)", max_digits=12, decimal_places=2)
    status = models.CharField("Holati", max_length=10, choices=Status.choices, default=Status.PENDING, db_index=True)

    # Tizimdagi tranzaksiya ID si: Payme "id" / Click "click_trans_id"
    provider_transaction_id = models.CharField("Tizimdagi tranzaksiya ID", max_length=64, blank=True)

    # Payme uchun maxsus maydonlar (vaqtlar millisekundlarda, Payme talabi bo'yicha)
    payme_state = models.SmallIntegerField("Payme state", choices=PaymeState.choices, null=True, blank=True)
    payme_create_time = models.BigIntegerField(null=True, blank=True)
    payme_perform_time = models.BigIntegerField(null=True, blank=True)
    payme_cancel_time = models.BigIntegerField(null=True, blank=True)
    cancel_reason = models.SmallIntegerField("Bekor qilish sababi", null=True, blank=True)

    # Click uchun: Prepare bosqichida biz qaytaradigan ID (merchant_prepare_id = Payment.pk)
    click_paydoc_id = models.CharField(max_length=64, blank=True)

    paid_at = models.DateTimeField("To'langan vaqti", null=True, blank=True)
    raw_data = models.JSONField("Oxirgi so'rov (debug)", default=dict, blank=True)

    class Meta:
        verbose_name = "To'lov"
        verbose_name_plural = "To'lovlar"
        ordering = ("-created_at",)
        constraints = [
            # Bir tizimda bitta tranzaksiya ID faqat bir marta uchraydi (takroriy callbacklardan himoya)
            models.UniqueConstraint(
                fields=["provider", "provider_transaction_id"],
                condition=~Q(provider_transaction_id=""),
                name="unique_provider_transaction",
            ),
        ]

    def __str__(self):
        return f"{self.get_provider_display()} — #{self.order_id} — {self.amount}"

    @property
    def amount_tiyin(self) -> int:
        """Payme summani tiyinda qabul qiladi (1 so'm = 100 tiyin)."""
        return int(self.amount * 100)

from django.conf import settings
from django.db import models


class AuditLogQuerySet(models.QuerySet):
    def update(self, **kwargs):  # pragma: no cover - himoya
        raise PermissionError("Audit Log yozuvlarini o'zgartirib bo'lmaydi.")

    def delete(self):  # pragma: no cover - himoya
        raise PermissionError("Audit Log yozuvlarini o'chirib bo'lmaydi.")


class AuditLog(models.Model):
    """
    Xodimlarning tizimdagi harakatlari tarixi. Faqat qo'shiladi — o'zgartirilmaydi va o'chirilmaydi
    (na kodda, na admin panelda). Yozish: apps.audit.services.log_action().
    """

    class Action(models.TextChoices):
        CREATE = "create", "Yaratildi"
        UPDATE = "update", "O'zgartirildi"
        DELETE = "delete", "O'chirildi"
        STATUS_CHANGE = "status_change", "Holat o'zgardi"
        CANCEL = "cancel", "Bekor qilindi"
        STOP_LIST = "stop_list", "Stop-list"
        ROLE_CHANGE = "role_change", "Rol o'zgardi"
        LOGIN = "login", "Tizimga kirdi"
        LOGOUT = "logout", "Tizimdan chiqdi"
        LOGIN_FAILED = "login_failed", "Kirish muvaffaqiyatsiz"
        LOCKOUT = "lockout", "Bloklandi (5 xato urinish)"
        PASSWORD_RESET = "password_reset", "Parol tiklandi (vaqtinchalik)"
        PASSWORD_CHANGE = "password_change", "Parol o'zgartirildi"
        PRICE_CHANGE = "price_change", "Narx o'zgardi"
        PAYMENT_CONFIRM = "payment_confirm", "To'lov tasdiqlandi"
        CASH_HANDOVER = "cash_handover", "Naqd pul kassaga topshirildi"
        EXPORT = "export", "Hisobot yuklab olindi"

    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="audit_logs", verbose_name="Kim",
    )
    # Foydalanuvchi keyin o'chirilsa yoki roli o'zgarsa ham, o'sha paytdagi holat saqlanib qoladi
    actor_repr = models.CharField("Kim (matn)", max_length=150, blank=True)
    actor_role = models.CharField("O'sha paytdagi rol", max_length=20, blank=True)
    action = models.CharField("Harakat", max_length=20, choices=Action.choices, db_index=True)
    object_type = models.CharField("Obyekt turi", max_length=100, blank=True, db_index=True, help_text="app_label.model")
    object_id = models.CharField("Obyekt ID", max_length=64, blank=True)
    object_repr = models.CharField("Obyekt", max_length=255, blank=True)
    changes = models.JSONField("O'zgarishlar", default=dict, blank=True, help_text='{"price": ["79000", "85000"]}')
    note = models.CharField("Izoh", max_length=255, blank=True)
    ip = models.GenericIPAddressField("IP", null=True, blank=True)
    user_agent = models.CharField("Brauzer", max_length=255, blank=True)
    created_at = models.DateTimeField("Vaqti", auto_now_add=True, db_index=True)

    objects = AuditLogQuerySet.as_manager()

    class Meta:
        verbose_name = "Audit yozuvi"
        verbose_name_plural = "Audit Log"
        ordering = ("-created_at",)
        indexes = [models.Index(fields=["object_type", "object_id"])]

    def __str__(self):
        return f"{self.created_at:%d.%m.%Y %H:%M} · {self.actor_repr or '—'} · {self.get_action_display()} · {self.object_repr}"

    def save(self, *args, **kwargs):
        if self.pk:
            raise PermissionError("Audit Log yozuvlarini o'zgartirib bo'lmaydi.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise PermissionError("Audit Log yozuvlarini o'chirib bo'lmaydi.")

from django.contrib import admin

from .models import Payment


@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    """To'lovlar faqat Click/Payme callback'lari orqali o'zgaradi — admin'da faqat ko'rish."""

    list_display = ("created_at", "order", "provider", "amount", "status", "provider_transaction_id", "paid_at")
    list_filter = ("provider", "status")
    search_fields = ("order__id", "provider_transaction_id")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

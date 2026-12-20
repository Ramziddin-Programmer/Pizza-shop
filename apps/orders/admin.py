from django import forms
from django.contrib import admin, messages
from modeltranslation.admin import TranslationAdmin

from apps.audit.mixins import AuditedAdminMixin

from .models import (
    AbandonedCart, DeliveryTariff, DeliveryZone, HappyHour, Order, OrderItem, OrderMessage, OrderRating, OrderStatusHistory,
    PromoBroadcast,
    PromoCode,
)


class OrderItemInline(admin.TabularInline):
    model = OrderItem
    extra = 0
    can_delete = False
    readonly_fields = ("product_name", "size_label", "base_price", "extras", "extras_price", "quantity", "is_gift")
    fields = readonly_fields

    def has_add_permission(self, request, obj=None):
        return False


class StatusHistoryInline(admin.TabularInline):
    model = OrderStatusHistory
    extra = 0
    can_delete = False
    readonly_fields = ("created_at", "old_status", "new_status", "changed_by", "note")
    fields = readonly_fields

    def has_add_permission(self, request, obj=None):
        return False


class OrderMessageInline(admin.TabularInline):
    """Mijoz ↔ kuryer chati (Telegram bot) — faqat o'qish uchun."""

    model = OrderMessage
    extra = 0
    can_delete = False
    fields = ("created_at", "sender", "kind", "text", "latitude", "longitude", "delivered")
    readonly_fields = fields
    verbose_name_plural = "💬 Mijoz ↔ kuryer chati"

    def has_add_permission(self, request, obj=None):
        return False


class OrderAdminForm(forms.ModelForm):
    class Meta:
        model = Order
        fields = "__all__"

    def clean_status(self):
        new_status = self.cleaned_data["status"]
        if self.instance.pk and "status" in self.changed_data:
            current = Order.objects.only("status").get(pk=self.instance.pk).status
            if current in Order.CLOSED_STATUSES:
                raise forms.ValidationError(
                    "Yakunlangan (Yetkazildi / Bekor qilindi) buyurtmaning holatini o'zgartirib bo'lmaydi: "
                    "bonus va keshbek hisobi buziladi. Kerak bo'lsa yangi buyurtma yarating."
                )
        return new_status


@admin.register(Order)
class OrderAdmin(AuditedAdminMixin, admin.ModelAdmin):
    form = OrderAdminForm
    list_display = ("__str__", "created_at", "customer_name", "phone", "status", "total", "payment_method", "payment_status", "source")
    list_filter = ("status", "payment_method", "payment_status", "source", "delivery_type")
    raw_id_fields = ("courier",)
    search_fields = ("id", "public_id", "customer_name", "phone", "address_text")
    date_hierarchy = "created_at"
    inlines = [OrderItemInline, StatusHistoryInline, OrderMessageInline]
    readonly_fields = (
        "public_id", "user", "source", "subtotal", "delivery_price", "promo_code", "discount",
        "auto_discount", "auto_discount_note", "bonus_used", "total", "bonus_earned", "telegram_chat_id", "created_at", "updated_at",
    )

    def save_model(self, request, obj, form, change):
        # Holat o'zgarishi set_status() orqali o'tadi: tarix + Audit Log yoziladi
        if change and "status" in form.changed_data:
            new_status = obj.status
            obj.status = Order.objects.only("status").get(pk=obj.pk).status
            super().save_model(request, obj, form, change)
            if not obj.set_status(new_status, changed_by=request.user, note="Admin panel"):
                messages.warning(request, f"#{obj.pk}: holat o'zgarmadi — buyurtma yakunlangan yoki holatni orqaga "
                                          f"qaytarib bo'lmaydi (faqat keyingi bosqichga yoki bekor qilish).")
            return
        super().save_model(request, obj, form, change)


@admin.register(PromoCode)
class PromoCodeAdmin(AuditedAdminMixin, TranslationAdmin):
    list_display = ("code", "discount_type", "value", "used_count", "usage_limit", "valid_until", "is_active")
    list_filter = ("discount_type", "is_active")
    search_fields = ("code",)


@admin.register(DeliveryTariff)
class DeliveryTariffAdmin(AuditedAdminMixin, admin.ModelAdmin):
    list_display = ("max_distance_km", "price", "estimated_minutes", "is_active")
    list_editable = ("price", "estimated_minutes", "is_active")


@admin.register(HappyHour)
class HappyHourAdmin(AuditedAdminMixin, admin.ModelAdmin):
    list_display = ("title", "start_time", "end_time", "discount_percent", "weekdays_display", "is_active")
    list_editable = ("is_active",)
    readonly_fields = ("created_by",)

    def save_model(self, request, obj, form, change):
        if not change:
            obj.created_by = request.user
        super().save_model(request, obj, form, change)


@admin.register(AbandonedCart)
class AbandonedCartAdmin(admin.ModelAdmin):
    list_display = ("user", "total", "updated_at", "reminded_at")
    readonly_fields = ("user", "items", "total", "reminded_at", "created_at", "updated_at")

    def has_add_permission(self, request):
        return False


@admin.register(PromoBroadcast)
class PromoBroadcastAdmin(admin.ModelAdmin):
    list_display = ("created_at", "audience", "created_by", "recipients", "sent", "failed")
    readonly_fields = [f.name for f in PromoBroadcast._meta.fields]

    def has_add_permission(self, request):
        return False  # yuborish — /dashboard/promotions/ orqali


@admin.register(DeliveryZone)
class DeliveryZoneAdmin(AuditedAdminMixin, admin.ModelAdmin):
    list_display = ("name", "price", "free_from", "estimated_minutes", "is_active", "sort_order")
    list_editable = ("price", "is_active", "sort_order")


@admin.register(OrderRating)
class OrderRatingAdmin(admin.ModelAdmin):
    """Mijozlar baholari (faqat ko'rish): umumiy, kuryer, teglar."""

    list_display = ("order", "rating", "courier_rating", "tags_display", "comment", "created_at")
    list_filter = ("rating", "courier_rating", "created_at")
    search_fields = ("order__id", "comment")
    readonly_fields = [f.name for f in OrderRating._meta.fields] + ["tags_display"]

    @admin.display(description="Teglar")
    def tags_display(self, obj):
        return ", ".join(obj.tag_labels)

    def has_add_permission(self, request):
        return False

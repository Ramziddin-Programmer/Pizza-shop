from django.contrib import admin, messages
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from django.shortcuts import redirect
from django.contrib.auth.forms import UserChangeForm, UserCreationForm

from apps.audit.mixins import AuditedAdminMixin

from .models import Address, BonusTransaction, User


class StaffCreationForm(UserCreationForm):
    class Meta:
        model = User
        fields = ("username", "first_name", "last_name", "email", "phone", "role")


class StaffChangeForm(UserChangeForm):
    class Meta:
        model = User
        fields = "__all__"


class AddressInline(admin.TabularInline):
    model = Address
    extra = 0
    fields = ("title", "address_text", "is_default")


@admin.register(User)
class UserAdmin(AuditedAdminMixin, BaseUserAdmin):
    """Xodim yaratish va rol berish — faqat Super Admin (admin'ga boshqa rol kira olmaydi)."""

    form = StaffChangeForm
    add_form = StaffCreationForm
    list_display = ("username", "display_name", "email", "phone", "role", "branch_id", "is_active", "must_change_password", "date_joined")
    list_filter = ("role", "is_active", "must_change_password", "language")
    search_fields = ("username", "first_name", "last_name", "email", "phone", "telegram_username")
    ordering = ("-date_joined",)
    readonly_fields = ("last_login", "date_joined", "bonus_balance", "password_changed_at", "created_by", "must_change_password")
    # Address — User sahifasida inline sifatida ishlatilmaydi (FK cheklovsiz, loyiha avval ikki bazada edi)
    inlines = []
    fieldsets = (
        (None, {"fields": ("username",)}),
        ("Shaxsiy ma'lumotlar", {"fields": ("first_name", "last_name", "email", "phone", "birth_date", "language")}),
        ("Rol va kirish", {"fields": ("role", "position", "branch", "is_active", "must_change_password", "password_changed_at", "created_by")}),
        ("Telegram", {"fields": ("telegram_id", "telegram_username")}),
        ("Bonus", {"fields": ("bonus_balance",)}),
        ("Sanalar", {"fields": ("last_login", "date_joined")}),
    )
    def add_view(self, request, form_url="", extra_context=None):
        """Xodim faqat panel orqali yaratiladi: 1 martalik parol ekranda bir marta ko'rinadi va Audit Log'ga yoziladi."""
        messages.info(request, "Xodimlar “Xodimlar” panelida yaratiladi (vaqtinchalik parol bilan).")
        return redirect("dashboard:admin_staff")

    def user_change_password(self, request, id, form_url=""):
        """Parolni hech kim qo'lda o'rnatmaydi — faqat "Parolni tiklash" (vaqtinchalik parol)."""
        messages.warning(request, "Parolni qo'lda o'rnatib bo'lmaydi. “Xodimlar” panelidagi “Parolni tiklash” tugmasidan foydalaning.")
        return redirect("dashboard:admin_staff")

    add_fieldsets = (
        (None, {
            "classes": ("wide",),
            "fields": ("username", "first_name", "last_name", "email", "phone", "role", "password1", "password2"),
        }),
    )


@admin.register(BonusTransaction)
class BonusTransactionAdmin(admin.ModelAdmin):
    list_display = ("created_at", "user", "type", "amount", "order", "comment")
    list_filter = ("type",)
    search_fields = ("comment",)
    raw_id_fields = ("user", "order")

    fields = ("user", "amount", "comment")

    def save_model(self, request, obj, form, change):
        # Admin qo'shgan bonus ham balansni atomar yangilashi va Audit Log'ga tushishi kerak
        from apps.audit.models import AuditLog
        from apps.audit.services import log_action

        tx = BonusTransaction.apply(obj.user, obj.amount, BonusTransaction.Type.MANUAL, comment=obj.comment)
        obj.pk = tx.pk
        log_action(AuditLog.Action.CREATE, tx, changes={"bonus_balance": ["", str(obj.user.bonus_balance)]}, request=request)

    def has_change_permission(self, request, obj=None):
        return False  # Balans faqat BonusTransaction.apply() orqali o'zgaradi

    def has_delete_permission(self, request, obj=None):
        return False

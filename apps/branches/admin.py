from django.contrib import admin

from apps.audit.mixins import AuditedAdminMixin

from .models import Branch, BranchPhoto, CourierLocation


class BranchPhotoInline(admin.TabularInline):
    model = BranchPhoto
    extra = 0


@admin.register(Branch)
class BranchAdmin(AuditedAdminMixin, admin.ModelAdmin):
    list_display = ("name", "address", "phone", "working_hours_display", "card_masked", "is_active", "sort_order")
    list_editable = ("is_active", "sort_order")
    search_fields = ("name", "address", "phone")
    inlines = [BranchPhotoInline]


@admin.register(CourierLocation)
class CourierLocationAdmin(admin.ModelAdmin):
    list_display = ("courier_id", "latitude", "longitude", "accuracy", "updated_at")
    readonly_fields = ("courier", "latitude", "longitude", "accuracy", "heading", "speed", "updated_at")

    def has_add_permission(self, request):
        return False

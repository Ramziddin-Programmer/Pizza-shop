from django.contrib import admin
from modeltranslation.admin import TranslationAdmin

from apps.audit.mixins import AuditedAdminMixin

from .models import Event, EventRequest, LegalPage, SiteSettings


@admin.register(SiteSettings)
class SiteSettingsAdmin(AuditedAdminMixin, TranslationAdmin):
    def has_add_permission(self, request):
        return not SiteSettings.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Event)
class EventAdmin(AuditedAdminMixin, TranslationAdmin):
    list_display = ("title", "is_active", "accepts_requests", "starts_at", "ends_at", "sort_order")
    list_editable = ("is_active", "accepts_requests", "sort_order")
    prepopulated_fields = {"slug": ("title_en",)}


@admin.register(EventRequest)
class EventRequestAdmin(admin.ModelAdmin):
    list_display = ("event", "name", "phone", "people", "created_at")
    list_filter = ("event",)
    search_fields = ("name", "phone", "comment")
    readonly_fields = ("event", "name", "phone", "people", "comment", "user", "created_at")


@admin.register(LegalPage)
class LegalPageAdmin(AuditedAdminMixin, TranslationAdmin):
    list_display = ("kind", "title", "version", "updated_at")
    readonly_fields = ("updated_at",)

    def has_delete_permission(self, request, obj=None):
        return False  # sayt havolalari shu hujjatlarga tayanadi

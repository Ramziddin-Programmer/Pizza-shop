from django.contrib import admin
from django.utils.html import format_html_join

from .models import AuditLog


@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    """Faqat ko'rish: yozuvni hech kim (Super Admin ham) o'zgartira yoki o'chira olmaydi."""

    list_display = ("created_at", "actor_repr", "actor_role", "action", "object_type", "object_repr", "short_changes", "ip")
    list_filter = ("action", "actor_role", "object_type", ("created_at", admin.DateFieldListFilter))
    search_fields = ("actor_repr", "object_repr", "object_id", "ip", "note")
    date_hierarchy = "created_at"
    readonly_fields = [f.name for f in AuditLog._meta.fields if f.name != "changes"] + ["changes_table"]
    exclude = ("changes",)
    list_per_page = 50

    @admin.display(description="O'zgarishlar")
    def short_changes(self, obj):
        return ", ".join(obj.changes.keys())[:80]

    @admin.display(description="O'zgarishlar (oldin → keyin)")
    def changes_table(self, obj):
        if not obj.changes:
            return "—"
        return format_html_join(
            "", "<div><b>{}</b>: {} → {}</div>", ((k, v[0], v[1]) for k, v in obj.changes.items())
        )

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

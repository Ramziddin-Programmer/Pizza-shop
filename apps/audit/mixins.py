from django.forms.models import model_to_dict

from .models import AuditLog
from .services import diff, log_action


class AuditedAdminMixin:
    """
    Django admin'dagi har bir yaratish / o'zgartirish / o'chirishni Audit Log'ga yozadi.
    Masalan: kim qaysi taomning narxini 79 000 dan 85 000 ga o'zgartirdi.
    """

    audit_exclude = ("updated_at", "created_at", "password", "last_login")

    def _snapshot(self, obj):
        if obj is None or obj.pk is None:
            return {}
        fields = [f.name for f in obj._meta.concrete_fields if f.name not in self.audit_exclude]
        return model_to_dict(obj, fields=fields)

    def save_model(self, request, obj, form, change):
        before = self._snapshot(type(obj).objects.filter(pk=obj.pk).first()) if change else {}
        super().save_model(request, obj, form, change)
        after = self._snapshot(obj)
        if not change:
            log_action(AuditLog.Action.CREATE, obj, request=request)
            return
        changes = diff(before, after)
        if not changes:
            return
        action = AuditLog.Action.UPDATE
        if set(changes) == {"is_available"}:
            action = AuditLog.Action.STOP_LIST
        elif "role" in changes:
            action = AuditLog.Action.ROLE_CHANGE
        log_action(action, obj, changes=changes, request=request)

    def save_formset(self, request, form, formset, change):
        """Inline'lar (masalan, o'lcham narxlari) ham yoziladi."""
        # formset.get_queryset() dagi obyektlar validatsiyada allaqachon yangi qiymatlarni olgan —
        # "oldingi" holatni bazadan qayta o'qiymiz
        before = {}
        if change:
            pks = [f.instance.pk for f in formset.forms if f.instance.pk]
            before = {o.pk: self._snapshot(o) for o in formset.model._default_manager.filter(pk__in=pks)}
        super().save_formset(request, form, formset, change)
        for obj in formset.new_objects:
            log_action(AuditLog.Action.CREATE, obj, request=request)
        for obj, _fields in formset.changed_objects:
            changes = diff(before.get(obj.pk, {}), self._snapshot(obj))
            if changes:
                log_action(AuditLog.Action.UPDATE, obj, changes=changes, request=request)
        for obj in formset.deleted_objects:
            log_action(AuditLog.Action.DELETE, obj, request=request, object_repr=str(obj))

    def delete_model(self, request, obj):
        repr_ = str(obj)
        log_action(AuditLog.Action.DELETE, obj, request=request, object_repr=repr_)
        super().delete_model(request, obj)

    def delete_queryset(self, request, queryset):
        for obj in queryset:
            log_action(AuditLog.Action.DELETE, obj, request=request, object_repr=str(obj))
        super().delete_queryset(request, queryset)

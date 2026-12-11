from django.apps import AppConfig


class CoreConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.core"
    verbose_name = "Asosiy sozlamalar"

    def ready(self):
        from . import checks  # noqa: F401 — production tekshiruvlari (manage.py check --deploy)

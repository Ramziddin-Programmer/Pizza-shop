from django.apps import AppConfig


class BranchesConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.branches"
    verbose_name = "Filiallar"

    def ready(self):
        from . import signals  # noqa: F401

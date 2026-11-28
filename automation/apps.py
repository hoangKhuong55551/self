from django.apps import AppConfig


class AutomationConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'automation'
    verbose_name = 'Tự động hoá'

    def ready(self):
        from . import signals  # noqa: F401

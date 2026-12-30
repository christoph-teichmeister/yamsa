"""Django application configuration for currencies."""

from django.apps import AppConfig


class CurrencyConfig(AppConfig):
    """Register the currency app and its default primary key type."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.currency"

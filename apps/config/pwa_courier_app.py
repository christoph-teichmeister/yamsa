from pwa_courier.apps import DjangoPWACourierAppConfig


class PwaCourierConfig(DjangoPWACourierAppConfig):
    # The package sets none, while its migration creates an AutoField: Django's default would make
    # makemigrations write a migration into site-packages.
    default_auto_field = "django.db.models.AutoField"
    default = True

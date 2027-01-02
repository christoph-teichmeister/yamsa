from django.contrib import admin
from pwa_courier.admin import PushSubscriptionAdmin
from pwa_courier.models import PushSubscription

admin.site.unregister(PushSubscription)


@admin.register(PushSubscription)
class YamsaPushSubscriptionAdmin(PushSubscriptionAdmin):
    list_filter = ("user",)

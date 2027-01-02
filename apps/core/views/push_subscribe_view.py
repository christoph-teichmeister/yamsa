import http
import json

from django.http import HttpRequest, HttpResponse
from pwa_courier.models import PushSubscription
from pwa_courier.settings import user_wants_push
from pwa_courier.views import PushSubscribeView as PwaCourierPushSubscribeView


class PushSubscribeView(PwaCourierPushSubscribeView):
    """Drops every account's row for the endpoint when the current user has push off.

    The package only drops that user's row. On a shared browser the previous account's notifications would keep
    showing up.
    """

    def post(self, request: HttpRequest, *args: object, **kwargs: object) -> HttpResponse:
        response = super().post(request, *args, **kwargs)
        if response.status_code == http.HTTPStatus.CREATED and not user_wants_push(request.user):
            # Validated by the package: a 201 means the body carries a subscription with an endpoint
            endpoint = json.loads(request.body)["subscription"]["endpoint"]
            PushSubscription.objects.filter(endpoint=endpoint).delete()
        return response

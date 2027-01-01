"""yamsa's web push guarantees, now provided by django-pwa-courier: a package update must not lose one."""

import http
import json
from unittest import mock

import pytest
from django.http import HttpResponse
from django.test import Client
from django.urls import reverse
from pwa_courier.models import PushSubscription
from pwa_courier.notifications import PUSH_TIMEOUT_SECONDS, Notification
from pwa_courier.pinned_session import PinnedHTTPSConnection

from apps.account.models import User
from apps.account.tests.factories import UserFactory

ENDPOINT = "https://webpush.example/push"


@pytest.mark.django_db
class TestPushSecurity:
    @pytest.fixture(autouse=True)
    def _setup(self, user: User) -> None:
        user.wants_to_receive_webpush_notifications = True
        user.save()
        self.user = user
        self.client = Client()
        self.client.force_login(user)

    def _post(
        self, status_type: str = "subscribe", endpoint: str = ENDPOINT, client: Client | None = None, **extra: object
    ) -> HttpResponse:
        payload = {
            "subscription": {"endpoint": endpoint, "keys": {"auth": "a", "p256dh": "p"}},
            "browser": "firefox",
            "user_agent": "ua",
            "status_type": status_type,
        }
        return (client or self.client).post(
            reverse("pwa_courier:push_subscribe"), data=json.dumps(payload), content_type="application/json", **extra
        )

    def _subscription(self, user: User, endpoint: str = ENDPOINT) -> PushSubscription:
        return PushSubscription.objects.create(user=user, endpoint=endpoint, browser="firefox", auth="a", p256dh="p")

    def test_post_without_csrf_token_is_rejected(self) -> None:
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.user)

        assert self._post(client=client).status_code == http.HTTPStatus.FORBIDDEN
        assert not PushSubscription.objects.exists()

    def test_post_with_csrf_header_stores_the_subscription(self) -> None:
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.user)
        client.get(reverse("account:detail", kwargs={"pk": self.user.pk}))
        token = client.cookies["csrftoken"].value

        assert self._post(client=client, HTTP_X_CSRFTOKEN=token).status_code == http.HTTPStatus.CREATED

    def test_anonymous_request_is_rejected(self) -> None:
        assert self._post(client=Client()).status_code == http.HTTPStatus.UNAUTHORIZED
        assert not PushSubscription.objects.exists()

    def test_subscribe_with_an_internal_endpoint_is_refused(self) -> None:
        response = self._post(endpoint="https://169.254.169.254/latest/meta-data")

        assert response.status_code == http.HTTPStatus.BAD_REQUEST
        assert not PushSubscription.objects.exists()

    def test_endpoint_belongs_to_the_account_that_subscribed_last(self) -> None:
        self._subscription(UserFactory())

        self._post()

        assert list(PushSubscription.objects.values_list("user", flat=True)) == [self.user.pk]

    def test_unsubscribe_cannot_remove_another_users_subscription(self) -> None:
        victim = self._subscription(UserFactory())

        self._post("unsubscribe")

        assert PushSubscription.objects.filter(pk=victim.pk).exists()

    def test_push_uses_the_pinned_session_and_a_timeout(self) -> None:
        self._subscription(self.user)

        with mock.patch("pwa_courier.notifications.webpush") as webpush:
            assert Notification(head="h", body="b").send_to(self.user) == [True]

        kwargs = webpush.call_args.kwargs
        assert kwargs["timeout"] == PUSH_TIMEOUT_SECONDS
        adapter = kwargs["requests_session"].get_adapter("https://push.example.com")
        pool = adapter.poolmanager.connection_from_url("https://push.example.com")
        assert pool.ConnectionCls is PinnedHTTPSConnection

    def test_a_stored_internal_endpoint_is_never_called(self) -> None:
        self._subscription(self.user, endpoint="https://localhost/push")

        with mock.patch("pwa_courier.notifications.webpush") as webpush:
            assert Notification(head="h", body="b").send_to(self.user) == [False]

        webpush.assert_not_called()

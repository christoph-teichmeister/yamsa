import json

import pytest
from django.test import Client
from django.urls import reverse
from pwa_courier.models import PushSubscription

from apps.account.models import User
from apps.account.tests.factories import UserFactory

pytestmark = pytest.mark.django_db


def test_a_user_without_push_removes_the_previous_accounts_subscription(client: Client, user: User) -> None:
    endpoint = "https://push.example.com/shared"
    PushSubscription.objects.create(user=UserFactory(), browser="firefox", endpoint=endpoint, auth="a", p256dh="p")
    user.wants_to_receive_webpush_notifications = False
    user.save()
    client.force_login(user)
    body = {
        "status_type": "subscribe",
        "subscription": {"endpoint": endpoint, "keys": {"auth": "a", "p256dh": "p"}},
        "browser": "firefox",
    }

    client.post(reverse("pwa_courier:push_subscribe"), json.dumps(body), content_type="application/json")

    assert not PushSubscription.objects.exists()

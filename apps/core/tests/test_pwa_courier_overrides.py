from pathlib import Path

import pwa_courier
import pytest
from django.contrib import admin
from django.test import Client
from django.urls import reverse
from pwa_courier.models import PushSubscription

from apps.account.models import User
from apps.account.tests.factories import GuestUserFactory
from apps.core import pwa_courier_messages


def test_the_service_worker_does_not_reveal_the_admin_path(settings: object, client: Client) -> None:
    body = client.get("/serviceworker.js").content.decode()

    assert settings.ADMIN_URL + "/" not in body
    assert "stopImmediatePropagation" in body
    assert body.index('"notificationclick"') < body.rindex('"notificationclick"')


def test_the_old_subscribe_url_still_answers(client: Client) -> None:
    assert client.post("/webpush/save/", "{}", content_type="application/json").status_code == 401
    assert reverse("pwa_courier:push_subscribe") == "/push/subscribe/"
    assert client.get("/handle-protocol/").status_code == 404


def test_the_admin_filters_subscriptions_by_user() -> None:
    assert admin.site.get_model_admin(PushSubscription).list_filter == ("user",)


@pytest.mark.parametrize(
    "message",
    [
        "We could not save your notification settings for this browser. Please try again.",
        'To get notifications from {{ name }}, tap Share and then "Add to Home Screen".',
        "translate 'Close'",
        "Created at",
        "Last confirmed at",
        "You seem to be offline",
        "Push subscription",
        "Push subscriptions",
        "The push endpoint must be a public https URL.",
    ],
)
def test_the_listed_translations_still_exist_in_the_package(message: str) -> None:
    templates = "".join(
        p.read_text() for p in Path(pwa_courier.__file__).parent.rglob("*") if p.suffix in (".html", ".py")
    )

    assert message in templates
    listed = Path(pwa_courier_messages.__file__).read_text()
    msgid = message.removeprefix("translate '").removesuffix("'").replace("{{ name }}", "%(name)s")
    assert msgid in listed


@pytest.mark.django_db
def test_the_install_hint_is_for_full_accounts_and_uses_the_short_name(client: Client, user: User) -> None:
    client.force_login(user)
    body = client.get(reverse("core:welcome"), follow=True).content.decode()
    assert "To get notifications from yamsa, tap" in body

    client.force_login(GuestUserFactory())
    assert "pwa-ios-install-hint" not in client.get(reverse("core:welcome"), follow=True).content.decode()

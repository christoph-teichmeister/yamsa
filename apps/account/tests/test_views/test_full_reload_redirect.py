import http

import pytest
from django.test import Client
from django.urls import reverse

from apps.account.models import User
from apps.account.tests.constants import DEFAULT_PASSWORD

pytestmark = pytest.mark.django_db


def test_an_htmx_login_loads_the_next_page_completely(client: Client, user: User) -> None:
    data = {"email": user.email, "password": DEFAULT_PASSWORD}

    response = client.post(reverse("account:login"), data, headers={"HX-Request": "true"})

    assert response.status_code == http.HTTPStatus.NO_CONTENT
    assert response.headers["HX-Redirect"] == reverse("core:welcome")
    assert client.session["_auth_user_id"] == str(user.pk)

from http import HTTPStatus

import pytest
from django.test.client import Client
from django.urls import reverse

from apps.account.models import User
from apps.account.tests.factories import GuestUserFactory, UserFactory
from apps.mcp.models import McpToken


@pytest.mark.django_db
class TestMcpTokenView:
    @pytest.fixture
    def signed_in(self, client: Client, mcp_user: User) -> Client:
        client.force_login(mcp_user)
        return client

    def test_token_is_shown_once_and_stored_hashed(self, signed_in: Client) -> None:
        response = signed_in.post(reverse("mcp:tokens"), {"name": "laptop", "lifetime_days": "30"})

        raw_token = response.context["new_token"]
        token = McpToken.objects.get()
        assert raw_token in response.content.decode()
        assert token.token_hash == McpToken.hash_token(raw_token)
        assert raw_token not in str(list(McpToken.objects.values()))
        assert "no-store" in response["Cache-Control"]
        assert raw_token not in signed_in.get(reverse("mcp:tokens")).content.decode()

    def test_privacy_notice_is_shown(self, signed_in: Client) -> None:
        assert "id=mcp-privacy-notice" in signed_in.get(reverse("mcp:tokens")).content.decode()

    def test_unknown_lifetime_creates_nothing(self, signed_in: Client) -> None:
        signed_in.post(reverse("mcp:tokens"), {"name": "forever", "lifetime_days": "99999"})

        assert not McpToken.objects.exists()

    @pytest.mark.parametrize("make_user", [UserFactory, GuestUserFactory])
    def test_without_the_flag_or_as_guest_is_403(self, client: Client, make_user: type) -> None:
        client.force_login(make_user())

        assert client.get(reverse("mcp:tokens")).status_code == HTTPStatus.FORBIDDEN

    def test_anonymous_is_sent_to_login(self, client: Client) -> None:
        assert client.get(reverse("mcp:tokens")).status_code == HTTPStatus.FOUND

    def test_revoke(self, signed_in: Client, mcp_user: User) -> None:
        token, _raw = McpToken.issue(user=mcp_user, name="t", lifetime_days=30)

        signed_in.post(reverse("mcp:token-revoke", kwargs={"pk": token.pk}))

        token.refresh_from_db()
        assert token.revoked_at is not None

    def test_revoke_asks_first_and_confirms_afterwards(self, signed_in: Client, mcp_user: User) -> None:
        token, _raw = McpToken.issue(user=mcp_user, name="t", lifetime_days=30)
        url = reverse("mcp:token-revoke", kwargs={"pk": token.pk})

        page = signed_in.get(reverse("mcp:tokens")).content.decode()
        response = signed_in.post(url, follow=True, headers={"hx-request": "true"})

        assert 'hx-confirm="Revoke this token?' in page
        assert "Token revoked." in response["HX-Trigger"]

    def test_nobody_revokes_a_foreign_token(self, signed_in: Client) -> None:
        token, _raw = McpToken.issue(user=UserFactory(mcp_enabled=True), name="t", lifetime_days=30)

        response = signed_in.post(reverse("mcp:token-revoke", kwargs={"pk": token.pk}))

        token.refresh_from_db()
        assert response.status_code == HTTPStatus.NOT_FOUND
        assert token.revoked_at is None

    @pytest.mark.parametrize("enabled", [True, False])
    def test_profile_links_to_the_page_only_with_the_flag(self, client: Client, enabled: bool) -> None:
        user = UserFactory(mcp_enabled=enabled)
        client.force_login(user)

        content = client.get(reverse("account:detail", kwargs={"pk": user.pk})).content.decode()

        assert ("id=mcp-access-link" in content) is enabled

    def test_page_says_that_a_password_change_revokes(self, signed_in: Client) -> None:
        assert "revokes all tokens" in signed_in.get(reverse("mcp:tokens")).content.decode()

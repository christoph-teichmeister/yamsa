import pytest
from django.contrib.auth.hashers import make_password
from django.contrib.auth.tokens import default_token_generator
from django.test.client import Client
from django.urls import reverse
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode

from apps.account.models import User
from apps.account.tests.constants import DEFAULT_PASSWORD
from apps.account.tests.factories import SuperuserFactory, UserFactory
from apps.mcp.models import McpToken

NEW_PASSWORD = "A-new-Passw0rd!"


@pytest.mark.django_db
class TestMcpTokenLifecycle:
    @pytest.fixture
    def token(self, mcp_user: User) -> McpToken:
        return McpToken.issue(user=mcp_user, name="t", lifetime_days=30)[0]

    @pytest.fixture
    def bystander(self, db: None) -> McpToken:
        return McpToken.issue(user=UserFactory(mcp_enabled=True), name="other", lifetime_days=30)[0]

    @staticmethod
    def _assert_revoked_only(token: McpToken, bystander: McpToken) -> None:
        token.refresh_from_db()
        bystander.refresh_from_db()
        assert token.revoked_at is not None
        assert bystander.revoked_at is None
        assert User.objects.get(pk=token.user_id).mcp_enabled is True

    def test_password_change_view_revokes(
        self, client: Client, mcp_user: User, token: McpToken, bystander: McpToken
    ) -> None:
        client.force_login(mcp_user)

        client.post(
            reverse("account:change-password", kwargs={"pk": mcp_user.pk}),
            {"old_password": DEFAULT_PASSWORD, "new_password": NEW_PASSWORD, "new_password_confirmation": NEW_PASSWORD},
        )

        self._assert_revoked_only(token, bystander)

    def test_password_reset_view_revokes(
        self, client: Client, mcp_user: User, token: McpToken, bystander: McpToken
    ) -> None:
        url = reverse(
            "account:reset-password",
            kwargs={
                "uidb64": urlsafe_base64_encode(force_bytes(mcp_user.pk)),
                "token": default_token_generator.make_token(mcp_user),
            },
        )
        # Django swaps the token in the URL for a session entry before the form is shown.
        form_url = client.get(url, follow=True).request["PATH_INFO"]

        client.post(form_url, {"new_password1": NEW_PASSWORD, "new_password2": NEW_PASSWORD})

        self._assert_revoked_only(token, bystander)

    @pytest.mark.parametrize(
        "change",
        [
            lambda user: user.set_password(NEW_PASSWORD),
            lambda user: user.set_unusable_password(),
            lambda user: setattr(user, "password", make_password(NEW_PASSWORD)),
        ],
        ids=["set_password", "unusable", "assigned"],
    )
    def test_saved_password_revokes(self, mcp_user: User, token: McpToken, bystander: McpToken, change: object) -> None:
        change(mcp_user)
        mcp_user.save()

        self._assert_revoked_only(token, bystander)

    def test_bulk_password_writes_revoke(self, mcp_user: User, token: McpToken, bystander: McpToken) -> None:
        mcp_user.password = make_password(NEW_PASSWORD)
        User.objects.bulk_update([mcp_user], ["password"])

        self._assert_revoked_only(token, bystander)

    def test_unrelated_save_and_hash_upgrade_keep_the_token(
        self, mcp_user: User, token: McpToken, settings: object
    ) -> None:
        mcp_user.name = "Renamed"
        mcp_user.save()
        settings.PASSWORD_HASHERS = [
            "django.contrib.auth.hashers.PBKDF2PasswordHasher",
            "django.contrib.auth.hashers.MD5PasswordHasher",
        ]
        old_hash = mcp_user.password

        assert mcp_user.check_password(DEFAULT_PASSWORD)

        assert User.objects.get(pk=mcp_user.pk).password != old_hash
        token.refresh_from_db()
        assert token.revoked_at is None

    @pytest.mark.parametrize("bulk", [False, True])
    def test_flag_off_deletes_and_on_does_not_revive(
        self, mcp_user: User, token: McpToken, bystander: McpToken, bulk: bool
    ) -> None:
        for enabled in (False, True):
            if bulk:
                User.objects.filter(pk=mcp_user.pk).update(mcp_enabled=enabled)
            else:
                mcp_user.mcp_enabled = enabled
                mcp_user.save()

        assert not McpToken.objects.filter(pk=token.pk).exists()
        assert McpToken.objects.filter(pk=bystander.pk).exists()

    def test_admin_change_form_deletes_on_flag_off(self, client: Client, mcp_user: User, token: McpToken) -> None:
        client.force_login(SuperuserFactory())
        url = reverse("admin:account_user_change", args=[mcp_user.pk])
        form = client.get(url).context["adminform"].form
        data = {name: value for name, value in form.initial.items() if value not in (None, False, [])}
        data.pop("mcp_enabled")
        data.pop("profile_picture", None)
        for inline in client.get(url).context["inline_admin_formsets"]:
            management = inline.formset.management_form
            data.update({management.add_prefix(name): 0 for name in management.fields})

        response = client.post(url, data)

        assert response.status_code == 302
        assert not McpToken.objects.filter(pk=token.pk).exists()

import http
from pathlib import Path

import pytest
from django.core.files.base import ContentFile
from django.test import Client
from django.urls import reverse
from pytest_django.fixtures import Settings

from apps.account.models import User
from apps.account.tests.test_utils import build_image_bytes, contains_attribute
from apps.account.views import UserDetailView
from apps.room.models import Room

pytestmark = pytest.mark.django_db


def has_superuser_admin_link(content: str) -> bool:
    return any(identifier in content for identifier in ("id=superuser-admin-link", 'id="superuser-admin-link"'))


def test_get_as_registered_user_own_profile(authenticated_client: Client, user: User) -> None:
    user.paypal_me_username = "paypalhandle"
    user.save()

    response = authenticated_client.get(reverse("account:detail", args=(user.id,)))

    assert response.status_code == http.HTTPStatus.OK
    assert response.template_name[0] == UserDetailView.template_name

    content = response.content.decode()
    assert "Your account overview" in content
    assert user.name in content
    assert user.email in content
    assert contains_attribute(content, "value", user.paypal_me_username)
    # No edit mode: every field of the own profile is editable straight away.
    assert "readonly" not in content
    assert contains_attribute(content, "id", "save-profile-button")
    assert not has_superuser_admin_link(content)


def test_get_as_registered_user_other_profile_of_room(
    authenticated_client: Client, room: Room, superuser: User
) -> None:
    room.users.add(superuser)

    response = authenticated_client.get(reverse("account:detail", args=(superuser.id,)))

    assert response.status_code == http.HTTPStatus.OK
    assert response.template_name[0] == UserDetailView.template_name

    content = response.content.decode()
    assert "Member profile" in content
    assert superuser.name in content
    assert superuser.email in content
    assert not has_superuser_admin_link(content)


def test_get_as_registered_user_other_profile_who_is_not_in_room(authenticated_client: Client, superuser: User) -> None:
    response = authenticated_client.get(reverse("account:detail", args=(superuser.id,)))

    assert response.status_code == http.HTTPStatus.FORBIDDEN

    content = response.content.decode().replace("\n", "")
    assert "You are not allowed" in content
    assert "to see this page" in content


def test_get_as_guest_own_profile(client: Client, guest_user: User) -> None:
    client.force_login(guest_user)
    response = client.get(reverse("account:detail", args=(guest_user.id,)))

    assert response.status_code == http.HTTPStatus.OK
    assert response.template_name[0] == UserDetailView.template_name

    content = response.content.decode()
    assert "Guest Mode" in content
    assert "Hi" in content
    assert guest_user.name in content
    assert not has_superuser_admin_link(content)


def test_get_as_guest_other_profile(client: Client, guest_user: User, user: User, room: Room) -> None:
    client.force_login(guest_user)
    user.paypal_me_username = "paypalhandle"
    user.save()

    assert room.users.filter(id=guest_user.id).exists()

    response = client.get(reverse("account:detail", args=(user.id,)))

    assert response.status_code == http.HTTPStatus.OK
    assert response.template_name[0] == UserDetailView.template_name

    content = response.content.decode()
    assert "Member profile" in content
    assert user.name in content
    assert user.email in content
    assert f"@{user.paypal_me_username}" in content
    assert not has_superuser_admin_link(content)


def test_get_as_superuser_own_profile(superuser_htmx_client: Client, superuser: User) -> None:
    response = superuser_htmx_client.get(reverse("account:detail", args=(superuser.id,)))

    assert response.status_code == http.HTTPStatus.OK
    assert response.template_name[0] == UserDetailView.template_name

    content = response.content.decode()
    assert "Your account overview" in content
    assert superuser.name in content
    assert superuser.email in content
    assert has_superuser_admin_link(content)


def test_get_as_superuser_other_profile(superuser_htmx_client: Client, superuser: User, user: User) -> None:
    assert not superuser.rooms.all().exists()

    response = superuser_htmx_client.get(reverse("account:detail", args=(user.id,)))

    assert response.status_code == http.HTTPStatus.OK
    assert response.template_name[0] == UserDetailView.template_name

    content = response.content.decode()
    assert "Member profile" in content
    assert user.name in content
    assert user.email in content
    assert not has_superuser_admin_link(content)


def test_profile_picture_shows_in_detail(
    tmp_path: Path, authenticated_client: Client, settings: Settings, user: User
) -> None:
    media_root = tmp_path / "media"
    media_root.mkdir()
    settings.MEDIA_ROOT = str(media_root)

    user.profile_picture.save("avatar.png", ContentFile(build_image_bytes()), save=True)

    response = authenticated_client.get(reverse("account:detail", args=(user.id,)))

    assert response.status_code == http.HTTPStatus.OK
    content = response.content.decode()
    profile_picture_url = user.profile_picture_url
    has_src_with_quotes = f'src="{profile_picture_url}"' in content
    has_src_without_quotes = f"src={profile_picture_url}" in content
    assert has_src_with_quotes or has_src_without_quotes


def test_profile_picture_fallbacks_to_default_when_missing(
    tmp_path: Path, authenticated_client: Client, settings: Settings, user: User
) -> None:
    media_root = tmp_path / "media"
    media_root.mkdir()
    settings.MEDIA_ROOT = str(media_root)

    user.profile_picture.save("avatar.png", ContentFile(build_image_bytes()), save=True)
    file_name = user.profile_picture.name
    user.profile_picture.storage.delete(file_name)
    user.refresh_from_db()

    response = authenticated_client.get(reverse("account:detail", args=(user.id,)))

    assert response.status_code == http.HTTPStatus.OK
    fallback_url = user.profile_picture_fallback_url
    assert user.profile_picture_url == fallback_url


def test_other_profile_picture_opens_a_full_size_dialog(
    tmp_path: Path, authenticated_client: Client, settings: Settings, room: Room, superuser: User
) -> None:
    media_root = tmp_path / "media"
    media_root.mkdir()
    settings.MEDIA_ROOT = str(media_root)

    room.users.add(superuser)
    superuser.profile_picture.save("avatar.png", ContentFile(build_image_bytes()), save=True)

    response = authenticated_client.get(reverse("account:detail", args=(superuser.id,)))

    assert response.status_code == http.HTTPStatus.OK
    content = response.content.decode()
    assert contains_attribute(content, "data-dialog-open", "profile-photo-preview-dialog")
    assert contains_attribute(content, "id", "profile-photo-preview-dialog")
    # The dialog shows the stored picture, not the placeholder. An upload is named by a uuid4, so
    # this URL is the only handle on it — the e2e locator matches on it.
    assert contains_attribute(content, "src", superuser.profile_picture_url)


def test_other_profile_without_picture_offers_no_dialog(
    authenticated_client: Client, room: Room, superuser: User
) -> None:
    room.users.add(superuser)

    response = authenticated_client.get(reverse("account:detail", args=(superuser.id,)))

    assert response.status_code == http.HTTPStatus.OK
    content = response.content.decode()
    # An initial has nothing to enlarge, so it stays a plain avatar rather than a dead control.
    assert "profile-photo-preview-dialog" not in content


@pytest.mark.django_db
def test_only_the_own_profile_touches_the_browser_subscription(
    authenticated_client: Client, user: User, room: Room, superuser: User
) -> None:
    room.users.add(superuser)

    own = authenticated_client.get(reverse("account:detail", args=(user.id,)))
    other = authenticated_client.get(reverse("account:detail", args=(superuser.id,)))

    assert "notificationsEnabled" in own.headers["HX-Trigger"]
    assert "HX-Trigger" not in other.headers

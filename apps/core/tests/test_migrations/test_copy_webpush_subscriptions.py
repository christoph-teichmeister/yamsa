from datetime import UTC, datetime
from importlib import import_module
from types import SimpleNamespace

import pytest
from django.db import connection
from pwa_courier.models import PushSubscription

from apps.account.models import User
from apps.account.tests.factories import UserFactory

migration = import_module("apps.core.migrations.0001_copy_webpush_subscriptions")


@pytest.mark.django_db
class TestCopyWebpushSubscriptions:
    @staticmethod
    def _copy() -> None:
        migration.copy_webpush_subscriptions(None, SimpleNamespace(connection=connection))

    @staticmethod
    def _create_legacy_table(rows: list[tuple[User, str, str, datetime]]) -> None:
        with connection.cursor() as cursor:
            cursor.execute(
                f"CREATE TABLE {migration.LEGACY_TABLE} (id integer PRIMARY KEY, user_id integer, "
                "browser varchar(100), user_agent varchar(500), endpoint varchar(500), auth varchar(100), "
                "p256dh varchar(100), created_at timestamp, lastmodified_at timestamp)"
            )
            for pk, (user, endpoint, auth, modified) in enumerate(rows, start=1):
                cursor.execute(
                    f"INSERT INTO {migration.LEGACY_TABLE} VALUES (%s, %s, 'firefox', 'ua', %s, %s, 'p', %s, %s)",  # noqa: S608 - module constant
                    [pk, user.pk, endpoint, auth, modified, modified],
                )

    def test_the_most_recent_row_per_endpoint_is_copied(self, user: User) -> None:
        other = UserFactory()
        older, newer = datetime(2026, 1, 1, tzinfo=UTC), datetime(2026, 6, 1, tzinfo=UTC)
        self._create_legacy_table(
            [
                (other, "https://push.example/shared", "newer", newer),
                (user, "https://push.example/shared", "older", older),
                (user, "https://push.example/own", "own", older),
            ]
        )

        self._copy()

        copied = {s.endpoint: s for s in PushSubscription.objects.all()}
        assert set(copied) == {"https://push.example/shared", "https://push.example/own"}
        shared = copied["https://push.example/shared"]
        assert (shared.user, shared.auth, shared.browser, shared.user_agent) == (other, "newer", "firefox", "ua")
        assert (shared.created_at, shared.last_confirmed_at) == (newer, newer)

    def test_a_fresh_database_has_nothing_to_copy(self) -> None:
        self._copy()

        assert not PushSubscription.objects.exists()

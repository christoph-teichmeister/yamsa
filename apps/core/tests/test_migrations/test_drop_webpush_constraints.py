from importlib import import_module
from unittest import mock

migration = import_module("apps.core.migrations.0002_drop_webpush_constraints")


def _schema_editor(vendor: str, tables: list[str]) -> mock.MagicMock:
    editor = mock.MagicMock()
    editor.connection.vendor = vendor
    editor.connection.introspection.table_names.return_value = tables
    editor.connection.introspection.get_constraints.return_value = {
        "pk": {"foreign_key": None},
        "user_fk": {"foreign_key": ("account_user", "id")},
    }
    editor.sql_delete_fk = "ALTER TABLE %(table)s DROP CONSTRAINT %(name)s"
    editor.quote_name.side_effect = lambda name: name
    return editor


class TestDropWebpushConstraints:
    def test_only_foreign_keys_are_dropped_and_the_table_stays(self) -> None:
        editor = _schema_editor("postgresql", [migration.LEGACY_TABLE])

        migration.drop_legacy_constraints(None, editor)

        editor.execute.assert_called_once_with(f"ALTER TABLE {migration.LEGACY_TABLE} DROP CONSTRAINT user_fk")

    def test_sqlite_drops_the_table(self) -> None:
        editor = _schema_editor("sqlite", [migration.LEGACY_TABLE])

        migration.drop_legacy_constraints(None, editor)

        editor.execute.assert_called_once_with(f"DROP TABLE {migration.LEGACY_TABLE}")

    def test_a_fresh_database_is_left_alone(self) -> None:
        editor = _schema_editor("postgresql", [])

        migration.drop_legacy_constraints(None, editor)

        editor.execute.assert_not_called()

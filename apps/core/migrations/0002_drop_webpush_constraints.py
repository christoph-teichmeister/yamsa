from django.db import migrations
from django.db.backends.base.schema import BaseDatabaseSchemaEditor

LEGACY_TABLE = "webpush_webpushinformation"


def drop_legacy_constraints(apps: object, schema_editor: BaseDatabaseSchemaEditor) -> None:
    # The table stays for one release: during the deploy (and after a failed build) the old code still
    # reads it. Its foreign keys must go, or removing a user fails: Django no longer cascades into it.
    connection = schema_editor.connection
    if LEGACY_TABLE not in connection.introspection.table_names():
        return
    if connection.vendor == "sqlite":
        # SQLite cannot drop a constraint, and only local databases run on it
        schema_editor.execute(f"DROP TABLE {LEGACY_TABLE}")
        return
    with connection.cursor() as cursor:
        constraints = connection.introspection.get_constraints(cursor, LEGACY_TABLE)
    for name, constraint in constraints.items():
        if constraint["foreign_key"]:
            schema_editor.execute(
                schema_editor.sql_delete_fk
                % {"table": schema_editor.quote_name(LEGACY_TABLE), "name": schema_editor.quote_name(name)}
            )


class Migration(migrations.Migration):
    dependencies = [("core", "0001_copy_webpush_subscriptions")]

    operations = [migrations.RunPython(drop_legacy_constraints, migrations.RunPython.noop)]

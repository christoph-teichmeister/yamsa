from django.db import migrations
from django.db.backends.base.schema import BaseDatabaseSchemaEditor

LEGACY_TABLE = "webpush_webpushinformation"

# pwa_courier allows one row per endpoint: the most recently written one wins.
COPY_SQL = f"""
    INSERT INTO pwa_courier_pushsubscription
        (user_id, browser, user_agent, endpoint, auth, p256dh, last_confirmed_at, created_at)
    SELECT user_id, browser, user_agent, endpoint, auth, p256dh, lastmodified_at, created_at
    FROM (
        SELECT *, ROW_NUMBER() OVER (PARTITION BY endpoint ORDER BY lastmodified_at DESC, id DESC) AS position
        FROM {LEGACY_TABLE}
    ) AS ranked
    WHERE position = 1
"""  # noqa: S608 - only a module constant is interpolated


def copy_webpush_subscriptions(apps: object, schema_editor: BaseDatabaseSchemaEditor) -> None:
    # The removed apps.webpush left its table behind; a fresh database never had it.
    connection = schema_editor.connection
    if LEGACY_TABLE not in connection.introspection.table_names():
        return
    with connection.cursor() as cursor:
        cursor.execute(COPY_SQL)


class Migration(migrations.Migration):
    initial = True

    dependencies = [("pwa_courier", "0001_initial")]

    operations = [migrations.RunPython(copy_webpush_subscriptions, migrations.RunPython.noop)]

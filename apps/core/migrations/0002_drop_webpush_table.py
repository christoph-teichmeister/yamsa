from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("core", "0001_copy_webpush_subscriptions")]

    # Left in place, its foreign key to the user would make removing a user fail: Django no longer knows
    # the table and so does not cascade into it.
    operations = [migrations.RunSQL("DROP TABLE IF EXISTS webpush_webpushinformation", migrations.RunSQL.noop)]

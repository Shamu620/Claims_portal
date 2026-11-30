from django.db import migrations

# This migration used to backfill the `days_pending` column, which migration 0013
# removes again (days pending is now computed in queries). It is kept as a no-op
# so the migration history stays intact on existing databases.


class Migration(migrations.Migration):

    dependencies = [
        ('claim_handling', '0007_add_claim_search_indexes_trimmed'),
    ]

    operations = [
        migrations.RunPython(migrations.RunPython.noop, migrations.RunPython.noop, elidable=True),
    ]

"""Settings for running the test suite without Postgres CREATEDB rights.

    python manage.py test --settings=EBIL_CLAIMS.test_settings

Uses in-memory SQLite. PostgreSQL-only indexes (trigram GIN) are skipped and
tables are built from the models instead of the Postgres-specific migrations.
To test against PostgreSQL instead, give the DB user CREATEDB and run
`python manage.py test` with the normal settings.
"""
from django.contrib.postgres.indexes import PostgresIndex

from .settings import *  # noqa: F401,F403

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": ":memory:",
        "TEST": {"MIGRATE": False},
    }
}
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]  # fast tests
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}

_original_create_sql = PostgresIndex.create_sql


def _create_sql(self, model, schema_editor, *args, **kwargs):
    if schema_editor.connection.vendor != "postgresql":
        return "SELECT 1"  # harmless no-op statement instead of a GIN index
    return _original_create_sql(self, model, schema_editor, *args, **kwargs)


PostgresIndex.create_sql = _create_sql

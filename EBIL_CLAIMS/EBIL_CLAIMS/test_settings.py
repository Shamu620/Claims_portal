"""Settings for the test suite.

    python manage.py test --settings=EBIL_CLAIMS.test_settings

Default: in-memory SQLite (no CREATEDB right needed). PostgreSQL-only indexes
(trigram GIN) are skipped and tables are built from the models.

CI / full fidelity: TEST_DB=postgres runs against PostgreSQL using the normal
DB settings (USE_LOCAL_DB / LOCAL_DB_* or DB_*), with real migrations. The DB
user needs the CREATEDB right.
"""
import os

from django.contrib.postgres.indexes import PostgresIndex

from .settings import *  # noqa: F401,F403
from .settings import DATABASES as _PROD_DATABASES

if os.getenv("TEST_DB", "").lower() == "postgres":
    DATABASES = _PROD_DATABASES
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": ":memory:",
            "TEST": {"MIGRATE": False},  # type: ignore[dict-item]
        }
    }

    _original_create_sql = PostgresIndex.create_sql

    def _create_sql(self, model, schema_editor, *args, **kwargs):
        if schema_editor.connection.vendor != "postgresql":
            return "SELECT 1"  # harmless no-op statement instead of a GIN index
        return _original_create_sql(self, model, schema_editor, *args, **kwargs)

    PostgresIndex.create_sql = _create_sql

PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]  # fast tests
# The test client speaks plain HTTP. With DEBUG=False (as in CI) the HTTPS
# redirect would answer every request with a 301 instead of the real page.
# Everything else (secure cookies, HSTS, CSP) stays as in production.
SECURE_SSL_REDIRECT = False
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.InMemoryStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}
CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "tests"}}
SESSION_ENGINE = "django.contrib.sessions.backends.db"
TASKS = {"default": {"BACKEND": "django.tasks.backends.immediate.ImmediateBackend", "QUEUES": ["default"]}}
EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
REQUIRE_ADMIN_2FA = False  # same default as production; 2FA tests opt in explicitly
LOG_FORMAT = "text"
LOGGING["handlers"]["console"]["formatter"] = "text"  # type: ignore[index]  # noqa: F405
LOGGING["root"]["level"] = "CRITICAL"  # type: ignore[index]  # noqa: F405
for _name in ("django", "core", "claim_handling", "user_accounts", "client"):
    LOGGING["loggers"][_name]["level"] = "CRITICAL"  # type: ignore[index]  # noqa: F405

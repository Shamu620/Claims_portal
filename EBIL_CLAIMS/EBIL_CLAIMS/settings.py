"""
Django settings for EBIL_CLAIMS project.

Every environment-specific value is read from the environment (or the `.env`
file next to manage.py). Nothing secret is hard-coded here.

Environment variables
---------------------
DEBUG                   "True" to enable debug mode. Defaults to False.
SECRET_KEY              Required when DEBUG is False.
ALLOWED_HOSTS           Comma-separated host names. Defaults to local hosts.
CSRF_TRUSTED_ORIGINS    Comma-separated origins incl. scheme, e.g. https://claims.example.com
BEHIND_HTTPS_PROXY      "True" when a reverse proxy terminates TLS and sets X-Forwarded-Proto.
SECURE_SSL_REDIRECT     "True"/"False" (production only). Defaults to True.
SECURE_HSTS_SECONDS     HSTS max-age in seconds (production only). Defaults to 31536000.
USE_LOCAL_DB            "True" to use the LOCAL_DB_* database settings.
REDIS_URL               e.g. redis://redis:6379/0. Shared cache for rate limits, counts and sessions.
                        Without it: per-process memory (DEBUG) or the database cache (production;
                        run `manage.py createcachetable` once - the Docker entrypoint does this).
TASKS_BACKEND           "database" to run background jobs (emails, large exports, report refresh)
                        in a separate `manage.py db_worker` process. Default "immediate" runs them
                        inside the request, which is always safe but slower for big exports.
SENTRY_DSN              Enables Sentry error tracking (no personal data is sent).
SENTRY_ENVIRONMENT      e.g. production / staging.
REQUIRE_ADMIN_2FA       "True" to require two-factor (TOTP) login for admins. Off by default for now.
IDLE_TIMEOUT_MINUTES    Sign-out after this many idle minutes. Defaults to 30.
LOG_FORMAT              "json" (default in production) or "text".
CONN_MAX_AGE            Seconds to keep DB connections open (local DB default 60, Supabase default 0).
"""
import os
import secrets
import warnings
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv

# Build paths inside the project like this: BASE_DIR / 'subdir'.
BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def env_bool(name, default=False):
    """Read a boolean from the environment. Accepts True/true/1/yes/on."""
    value = os.getenv(name)
    if value is None or value.strip() == "":
        return default
    return value.strip().lower() in ("1", "true", "yes", "on")


def env_list(name, default=""):
    """Read a comma-separated list from the environment, dropping blanks."""
    return [item.strip() for item in os.getenv(name, default).split(",") if item.strip()]


# SECURITY WARNING: don't run with debug turned on in production!
DEBUG = env_bool("DEBUG", False)

# Host-header validation. Never use '*' here.
ALLOWED_HOSTS = env_list("ALLOWED_HOSTS", "localhost,127.0.0.1,0.0.0.0,[::1]")

# SECURITY WARNING: keep the secret key used in production secret!
SECRET_KEY = os.getenv("SECRET_KEY", "").strip()
if not SECRET_KEY:
    if DEBUG:
        # Development only: a throw-away key. Sessions do not survive a restart.
        SECRET_KEY = "django-insecure-dev-" + secrets.token_urlsafe(50)
        warnings.warn("SECRET_KEY is not set; using a temporary development key.")
    else:
        raise ImproperlyConfigured("The SECRET_KEY environment variable must be set when DEBUG is False.")

# ---------------------------------------------------------------------------
# Cookies, CSRF and HTTPS
# ---------------------------------------------------------------------------
SESSION_COOKIE_HTTPONLY = True     # JavaScript cannot read the session cookie
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_HTTPONLY = False       # JS reads the CSRF token to send it in the X-CSRFToken header
CSRF_COOKIE_SAMESITE = "Lax"
CSRF_TRUSTED_ORIGINS = env_list("CSRF_TRUSTED_ORIGINS")

# Render sets this to the service's public host name (e.g. novact-claims.onrender.com).
RENDER_EXTERNAL_HOSTNAME = os.getenv("RENDER_EXTERNAL_HOSTNAME", "").strip()
if RENDER_EXTERNAL_HOSTNAME:
    ALLOWED_HOSTS.append(RENDER_EXTERNAL_HOSTNAME)
    CSRF_TRUSTED_ORIGINS.append(f"https://{RENDER_EXTERNAL_HOSTNAME}")

if env_bool("BEHIND_HTTPS_PROXY", False):
    # Only enable when the proxy always overwrites X-Forwarded-Proto.
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

SESSION_COOKIE_SECURE = not DEBUG  # cookies only over HTTPS in production
CSRF_COOKIE_SECURE = not DEBUG
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"

if not DEBUG:
    SECURE_SSL_REDIRECT = env_bool("SECURE_SSL_REDIRECT", True)
    SECURE_HSTS_SECONDS = int(os.getenv("SECURE_HSTS_SECONDS", "31536000"))
    SECURE_HSTS_INCLUDE_SUBDOMAINS = env_bool("SECURE_HSTS_INCLUDE_SUBDOMAINS", False)
    SECURE_HSTS_PRELOAD = env_bool("SECURE_HSTS_PRELOAD", False)
    # The health check / plain-HTTP container probe can be exempted here if needed.
    SECURE_REDIRECT_EXEMPT = env_list("SECURE_REDIRECT_EXEMPT")

LOGIN_URL = "login_page"
LOGIN_REDIRECT_URL = "dashboard"

# ---------------------------------------------------------------------------
# Content-Security-Policy (Django's built-in CSP). No inline scripts anywhere:
# even if an escaping bug came back, injected <script> would not run.
# ---------------------------------------------------------------------------
from django.utils.csp import CSP  # noqa: E402

SECURE_CSP = {
    "default-src": [CSP.SELF],
    "script-src": [CSP.SELF],
    "style-src": [CSP.SELF],
    "img-src": [CSP.SELF, "data:", "blob:"],
    "font-src": [CSP.SELF],
    "connect-src": [CSP.SELF],
    "object-src": [CSP.NONE],
    "base-uri": [CSP.SELF],
    "form-action": [CSP.SELF],
    "frame-ancestors": [CSP.NONE],
}

# Sessions end after this much inactivity (a warning dialog appears one minute before).
IDLE_TIMEOUT_SECONDS = int(os.getenv("IDLE_TIMEOUT_MINUTES", "30")) * 60
# Two-factor login is switched OFF for now (the code is kept; set REQUIRE_ADMIN_2FA=True to enable).
REQUIRE_ADMIN_2FA = env_bool("REQUIRE_ADMIN_2FA", False)
OTP_TOTP_ISSUER = "Novact Claims"
SLOW_REQUEST_MS = int(os.getenv("SLOW_REQUEST_MS", "1000"))
SLOW_QUERY_MS = int(os.getenv("SLOW_QUERY_MS", "500"))

# ---------------------------------------------------------------------------
# Email
# ---------------------------------------------------------------------------
# For development you can print emails to the console instead:
#   EMAIL_BACKEND=django.core.mail.backends.console.EmailBackend
EMAIL_BACKEND = os.getenv("EMAIL_BACKEND", "django.core.mail.backends.smtp.EmailBackend")
EMAIL_HOST = os.getenv("EMAIL_HOST")
EMAIL_PORT = int(os.getenv("EMAIL_PORT", "587"))  # smtplib needs an int
EMAIL_HOST_USER = os.getenv("EMAIL_HOST_USER")
EMAIL_HOST_PASSWORD = os.getenv("EMAIL_HOST_PASSWORD")
EMAIL_USE_TLS = True
EMAIL_TIMEOUT = int(os.getenv("EMAIL_TIMEOUT", "15"))  # never block a worker forever on SMTP
DEFAULT_FROM_EMAIL = os.getenv("DEFAULT_FROM_EMAIL")

# ---------------------------------------------------------------------------
# Application definition
# ---------------------------------------------------------------------------
INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.postgres",
    "django.contrib.humanize",
    "rest_framework",
    "django_otp",
    "django_otp.plugins.otp_totp",
    "django_otp.plugins.otp_static",
    "django_tasks_db",
    "core",
    "claim_handling",
    "user_accounts",
]

MIDDLEWARE = [
    "core.middleware.HealthCheckMiddleware",      # /healthz, /readyz (before host checks)
    "core.middleware.RequestIDMiddleware",        # X-Request-ID on every response and log line
    "django.middleware.security.SecurityMiddleware",
    "django.middleware.csp.ContentSecurityPolicyMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",  # serves static files
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django_otp.middleware.OTPMiddleware",
    "core.middleware.UserContextMiddleware",
    "core.middleware.IdleTimeoutMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    # Users holding a temporary password must change it before using the portal.
    "user_accounts.middleware.ForcePasswordChangeMiddleware",
    # Admins must confirm a TOTP code every session.
    "core.middleware.AdminTwoFactorMiddleware",
]

ROOT_URLCONF = "EBIL_CLAIMS.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "django.template.context_processors.csp",
                "core.context_processors.portal",
            ],
        },
    },
]

WSGI_APPLICATION = "EBIL_CLAIMS.wsgi.application"

# ---------------------------------------------------------------------------
# Database
# ---------------------------------------------------------------------------
if env_bool("USE_LOCAL_DB", False):
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": os.getenv("LOCAL_DB_NAME"),
            "USER": os.getenv("LOCAL_DB_USER"),
            "PASSWORD": os.getenv("LOCAL_DB_PASSWORD"),
            "HOST": os.getenv("LOCAL_DB_HOST", "localhost"),
            "PORT": os.getenv("LOCAL_DB_PORT", "5432"),
            # Reuse connections instead of reconnecting on every request.
            "CONN_MAX_AGE": int(os.getenv("CONN_MAX_AGE", "60")),
            "CONN_HEALTH_CHECKS": True,
        }
    }
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": os.environ.get("DB_NAME"),
            "USER": os.environ.get("DB_USER"),
            "PASSWORD": os.environ.get("DB_PASSWORD"),
            "HOST": os.environ.get("DB_HOST"),
            "PORT": os.environ.get("DB_PORT", "6543"),
            # Port 6543 is Supabase's PgBouncer in transaction mode, which does
            # not support server-side cursors (used by QuerySet.iterator()).
            "DISABLE_SERVER_SIDE_CURSORS": True,
            # PgBouncer already pools connections; keep Django's at 0 unless told otherwise.
            "CONN_MAX_AGE": int(os.getenv("CONN_MAX_AGE", "0")),
            "CONN_HEALTH_CHECKS": True,
            "OPTIONS": {  # type: ignore[dict-item]
                "sslmode": "require",  # Supabase requires SSL
                # The transaction pooler may hand each transaction a different server
                # connection, so never use server-side prepared statements. This makes
                # persistent connections (CONN_MAX_AGE > 0) safe behind the pooler.
                "prepare_threshold": None,
            },
        }
    }

# ---------------------------------------------------------------------------
# Cache: rate limits, counts, sessions and rendered report fragments.
# Redis is shared by every gunicorn worker. Without Redis, production falls
# back to the database cache (also shared); development uses local memory.
# ---------------------------------------------------------------------------
REDIS_URL = os.getenv("REDIS_URL", "").strip()
if REDIS_URL:
    CACHES = {"default": {"BACKEND": "django.core.cache.backends.redis.RedisCache", "LOCATION": REDIS_URL,
                          "KEY_PREFIX": "ebil", "TIMEOUT": 300}}
elif DEBUG:
    CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "ebil-claims"}}
else:
    CACHES = {"default": {"BACKEND": "django.core.cache.backends.db.DatabaseCache", "LOCATION": "django_cache"}}

SESSION_ENGINE = "django.contrib.sessions.backends.cached_db"

# ---------------------------------------------------------------------------
# Background tasks (django.tasks). "database" needs a `manage.py db_worker` process.
# ---------------------------------------------------------------------------
_TASK_BACKENDS = {
    "database": "django_tasks_db.DatabaseBackend",
    "immediate": "django.tasks.backends.immediate.ImmediateBackend",
}
TASKS_BACKEND = os.getenv("TASKS_BACKEND", "immediate").strip().lower()
if TASKS_BACKEND not in _TASK_BACKENDS:
    raise ImproperlyConfigured(f"TASKS_BACKEND must be one of {sorted(_TASK_BACKENDS)}")
TASKS = {"default": {"BACKEND": _TASK_BACKENDS[TASKS_BACKEND], "QUEUES": ["default"]}}

# Exports larger than this run as a background job ("We're preparing your file...").
SYNC_EXPORT_MAX_ROWS = int(os.getenv("SYNC_EXPORT_MAX_ROWS", "5000"))

# Export files. Never served publicly: only through an authenticated view.
MEDIA_ROOT = BASE_DIR / "media"

# ---------------------------------------------------------------------------
# Password validation
# ---------------------------------------------------------------------------
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# ---------------------------------------------------------------------------
# Internationalization
# ---------------------------------------------------------------------------
LANGUAGE_CODE = "en-us"
TIME_ZONE = "Africa/Nairobi"  # IANA name, not 'EAT'
USE_I18N = True
USE_TZ = True

# ---------------------------------------------------------------------------
# Static files (WhiteNoise: compression + cache busting)
# ---------------------------------------------------------------------------
STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "production_static"  # collectstatic target

STORAGES = {
    "default": {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
    },
    "staticfiles": {
        "BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage",
    },
}

# ---------------------------------------------------------------------------
# Requests and sessions
# ---------------------------------------------------------------------------
DATA_UPLOAD_MAX_MEMORY_SIZE = 10 * 1024 * 1024  # 10 MB limit for JSON payloads
SESSION_EXPIRE_AT_BROWSER_CLOSE = True
SESSION_COOKIE_AGE = 86400  # 1 day (the idle timeout above signs users out much earlier)

# ---------------------------------------------------------------------------
# Django REST framework
# ---------------------------------------------------------------------------
REST_FRAMEWORK = {
    "DATETIME_FORMAT": "%Y-%m-%d, %H:%M",
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework.authentication.SessionAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.IsAuthenticated",
    ],
    # Must be a list/tuple, never a bare string. orjson is several times faster.
    "DEFAULT_RENDERER_CLASSES": (
        ["core.json.ORJSONRenderer", "rest_framework.renderers.BrowsableAPIRenderer"]
        if DEBUG
        else ["core.json.ORJSONRenderer"]  # no browsable API in production
    ),
}

# ---------------------------------------------------------------------------
# Logging: structured JSON with the request ID on every line.
# ---------------------------------------------------------------------------
LOG_FORMAT = os.getenv("LOG_FORMAT", "text" if DEBUG else "json")
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "filters": {"request_context": {"()": "core.logging.RequestContextFilter"}},
    "formatters": {
        "json": {"()": "core.logging.JsonFormatter"},
        "text": {"format": "{asctime} {levelname} [{request_id}] {name}: {message}", "style": "{"},
    },
    "handlers": {
        "console": {"class": "logging.StreamHandler", "formatter": LOG_FORMAT, "filters": ["request_context"]},
    },
    "root": {"handlers": ["console"], "level": "WARNING"},
    "loggers": {
        "django": {"handlers": ["console"], "level": "INFO" if DEBUG else "WARNING", "propagate": False},
        "core": {"handlers": ["console"], "level": "INFO", "propagate": False},
        "claim_handling": {"handlers": ["console"], "level": "INFO", "propagate": False},
        "user_accounts": {"handlers": ["console"], "level": "INFO", "propagate": False},
        "client": {"handlers": ["console"], "level": "INFO", "propagate": False},
    },
}

# ---------------------------------------------------------------------------
# Error tracking (Sentry). Only IDs are attached, never names or emails.
# Browser errors are reported to /api/client-errors/ and logged, so Sentry's
# logging integration picks them up without shipping the Sentry browser SDK.
# ---------------------------------------------------------------------------
SENTRY_DSN = os.getenv("SENTRY_DSN", "").strip()
if SENTRY_DSN:
    import sentry_sdk

    sentry_sdk.init(  # type: ignore[call-arg]
        dsn=SENTRY_DSN,
        environment=os.getenv("SENTRY_ENVIRONMENT", "production"),
        send_default_pii=False,
        traces_sample_rate=float(os.getenv("SENTRY_TRACES_SAMPLE_RATE", "0.05")),
    )

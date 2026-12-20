import os
from pathlib import Path
import sys

import dj_database_url
from django.core.exceptions import ImproperlyConfigured
import environ

# Read in both contexts — host-native (manage.py, pytest) and in-container via
# the compose bind mount. Explicit container env wins: read_env uses setdefault.
BASE_DIR = Path(__file__).resolve().parent.parent
_env_file = BASE_DIR / "config" / ".env"
environ.Env.read_env(_env_file)

env = environ.Env(
    DEBUG=(bool, False),
    SECRET_KEY=(str, "django-insecure"),
    ALLOWED_HOSTS=(list, ["localhost", "127.0.0.1"]),
    CORS_ALLOWED_ORIGINS=(list, ["http://localhost:3000", "http://localhost:8000"]),
    CSRF_TRUSTED_ORIGINS=(list, ["http://localhost:3000", "http://localhost:8000"]),
    SESSION_COOKIE_DOMAIN=(str, None),
    CSRF_COOKIE_DOMAIN=(str, None),
    # Blanket buckets; the 10:1 anon:user ratio is deliberate. History: archetype-pal/backend#168.
    DRF_THROTTLE_ANON_RATE=(str, "3000/hour"),
    DRF_THROTTLE_USER_RATE=(str, "30000/hour"),
    DRF_NUM_PROXIES=(int, None),
    SEARCH_AUTO_SYNC=(bool, True),
    # Baked into the image by CD; "dev" whenever the code runs from a
    # working tree rather than a published build.
    APP_VERSION=(str, "dev"),
    APP_COMMIT=(str, "unknown"),
    IIIF_HOST=(str, "http://localhost:8182/"),
    # Server-to-server address for the same IIIF image server, used only when
    # this process itself needs to fetch from it (info.json probes). IIIF_HOST
    # is the public/browser-facing address — inside Docker Compose that's
    # typically `localhost`, which resolves to the calling container itself,
    # not SIPI. Empty means "same as IIIF_HOST" (no Docker split to make).
    IIIF_INTERNAL_HOST=(str, ""),
    MEILISEARCH_URL=(str, "http://localhost:7700"),
    MEILISEARCH_API_KEY=(str, ""),
    MEILISEARCH_INDEX_PREFIX=(str, ""),
    SITE_NAME=(str, "Archetype"),
    FRONTEND_URL=(str, ""),  # empty: the first CORS_ALLOWED_ORIGINS entry
    HISTORICAL_ITEM_TYPES=(
        list,
        [
            "Agreement",
            "Brieve",
            "Brieve-Charter",
            "Charter",
            "Charter/Brieve",
            "Diploma",
            "Inquest",
            "Letter",
            "Memorandum",
            "Notification",
            "Notitia",
            "Papal letter",
            "Receipt",
            "Settlement",
        ],
    ),
    HISTORICAL_ITEM_HAIR_TYPES=(list, ["FHFH", "FHHF", "HFFH", "HFHF", "Mixed"]),
    REPOSITORY_TYPES=(list, ["Library", "Institution", "Person", "Online Resource", "Unknown"]),
    CHARACTER_ITEM_TYPES=(list, ["Majuscule Letter", "Minuscule Letter", "Numeral", "Punctuation", "Symbol", "Accent"]),
    CELERY_BROKER_URL=(str, "redis://redis:6379/0"),
    CELERY_RESULT_BACKEND=(str, "redis://redis:6379/0"),
    # Machine learning. Off by default and deliberately so: the app ships inert,
    # and no inference can run until someone turns it on. Caps are in millionths
    # of a currency unit, measured over a rolling 24h. The total defaults to $10,
    # and hosted providers are refused unless it is above 0; self-hosted ones cost
    # nothing, so 0 lets them run. 0 disables the per-actor cap.
    ML_INFERENCE_ENABLED=(bool, False),
    ML_HOSTED_PROVIDERS_ENABLED=(bool, False),
    ML_DAILY_COST_CAP_MICROS=(int, 10_000_000),
    ML_DAILY_COST_CAP_MICROS_PER_ACTOR=(int, 0),
    # Bulk runs stop filing once this many undecided items wait for a reviewer
    # (§8.6): about a working week of one person's review at each kind's pace.
    # A reader's request for one page is not a bulk run and is not stopped.
    ML_REVIEW_LIMIT_LETTERS=(int, 1000),
    ML_REVIEW_LIMIT_CHARTERS=(int, 100),
    ML_REVIEW_LIMIT_DRAFTS=(int, 50),
    # Which hosted provider Ask Archetype calls.
    ML_AGENT_PROVIDER=(str, "openrouter"),
    ML_CLAUDE_MODEL=(str, "claude-opus-5-5"),
    # OpenRouter is the default hosted provider: one key across many models, so
    # the model is a per-call choice rather than a new integration each time.
    ML_OPENROUTER_API_KEY=(str, ""),
    ML_OPENROUTER_MODEL=(str, "anthropic/claude-opus-5.5"),
    # Off by default: routing is restricted to upstreams that do not log prompts
    # for training, because the corpus includes five archives' photography.
    ML_OPENROUTER_ALLOW_DATA_COLLECTION=(bool, False),
    # Empty means "any upstream OpenRouter deems non-logging". Naming providers
    # here pins the recipient outright, at the cost of fallbacks.
    ML_OPENROUTER_ALLOWED_PROVIDERS=(list, []),
    # The public agent's own throttle rate (W3.1). Separate from `anon` because
    # one agent question costs a model call and a plain page view does not, so
    # they cannot share a rate. Read by the throttle classes in `apps.agents`
    # directly, not through DRF's scope table, which is empty under DEBUG.
    DRF_THROTTLE_AGENT_RATE=(str, "10/hour"),
    # How long the public agent may work on one question. It answers within the
    # request, and nginx gives a proxied request 60 seconds before it sends a 504
    # in the agent's place, so this stays short of that. Raise both together.
    AGENT_DEADLINE_SECONDS=(int, 50),
    # The self-hosted glyph encoder (embedder/), e.g. http://embedder:8080. Unset, the
    # `dinov2` provider refuses every call.
    ML_EMBEDDER_URL=(str, ""),
    # The palaeography tutor (W4.4, apps.learn). It runs on the hosted Claude
    # provider, so it is off until ML_INFERENCE_ENABLED and
    # ML_HOSTED_PROVIDERS_ENABLED are both on.
    LEARN_TUTOR_MODEL=(str, "claude-fable-5-1"),
    LEARN_TUTOR_EFFORT=(str, "high"),
    # Who may upload a picture of their own: "signed-in", "anyone" or "nobody".
    # Pages from the corpus are open to everyone either way. An anonymous upload
    # is a stranger's picture stored on our server and sent to a hosted model.
    LEARN_UPLOADS=(str, "signed-in"),
    # Per requester over a rolling day, and per walkthrough.
    LEARN_DAILY_SESSIONS=(int, 10),
    LEARN_QUESTIONS_PER_SESSION=(int, 20),
    # Where the pictures the tutor sees are kept. Outside MEDIA_ROOT on purpose:
    # nginx and SIPI serve that by path, and a student's upload must only be
    # reachable through its session.
    LEARN_STORAGE_DIR=(str, "storage/learn/"),
    LEARN_RETENTION_DAYS=(int, 30),
    # Seconds a lesson or an answer may run before its worker gives up on it.
    LEARN_TIME_LIMIT=(int, 1800),
    DRF_THROTTLE_LEARN_RATE=(str, "30/hour"),
    # How often one account may ask a model about a shape in the viewer (W3.5, W3.6).
    DRF_THROTTLE_ASSIST_RATE=(str, "60/hour"),
    # The self-hosted reader (htr/), e.g. http://htr:8080. Unset, the `kraken` provider refuses every call.
    ML_HTR_URL=(str, ""),
    # Redis database behind Django's caches: throttle counters, cross-process locks.
    CACHE_URL=(str, "redis://redis:6379/1"),
    # Production HTTPS hardening (only applied when DEBUG is off).
    SECURE_SSL_REDIRECT=(bool, True),
    SECURE_HSTS_SECONDS=(int, 60 * 60 * 24 * 365),
    APP_LOG_LEVEL=(str, "INFO"),
    LOG_IN_FILE=(bool, False),
    # Chunked image uploads (apps.uploads)
    UPLOADS_MAX_BYTES=(int, 6 * 1024**3),
    UPLOADS_CHUNK_SIZE=(int, 100 * 1024**2),
    UPLOADS_TMP_DIR=(str, "storage/uploads_tmp/"),
    # SIPI base URL used by the ingest worker's tile smoke test. Empty means
    # "use IIIF_HOST" — override when the worker reaches SIPI on an internal
    # hostname (e.g. http://image_server:1024/ inside Docker Compose).
    UPLOADS_SIPI_BASE_URL=(str, ""),
    UPLOADS_STALE_AFTER_DAYS=(int, 7),
    # Ceiling on one ingest run (assemble + convert + tile check), in seconds.
    UPLOADS_INGEST_TIME_LIMIT=(int, 3600),
    # branding/ logo files (apps.common) not referenced by the stored
    # branding.logoUrl, older than this many hours, are orphans.
    BRANDING_LOGO_STALE_AFTER_HOURS=(int, 24),
    # Error-notification email (ADMINS) and outgoing mail (SMTP).
    ADMIN_EMAILS=(list, []),
    SERVER_EMAIL=(str, "root@localhost"),
    DEFAULT_FROM_EMAIL=(str, "webmaster@localhost"),
    EMAIL_BACKEND=(str, "django.core.mail.backends.console.EmailBackend"),
    EMAIL_HOST=(str, "localhost"),
    EMAIL_PORT=(int, 587),
    EMAIL_HOST_USER=(str, ""),
    EMAIL_HOST_PASSWORD=(str, ""),
    EMAIL_USE_TLS=(bool, True),
    EMAIL_TIMEOUT=(int, 10),
)

# Tests run with DEBUG off and the insecure SECRET_KEY default; the production
# guards below must not fire in that path. conftest sets USE_SQLITE_FOR_TESTS
# before django.setup(); PYTEST_CURRENT_TEST / "test" in argv cover the rest.
_RUNNING_TESTS = (
    os.environ.get("USE_SQLITE_FOR_TESTS") == "1" or "PYTEST_CURRENT_TEST" in os.environ or "test" in sys.argv
)

SITE_NAME = env("SITE_NAME")
# Where links in outgoing emails point. Every deployment already names its
# frontend origin in CORS_ALLOWED_ORIGINS, so that is the default.
FRONTEND_URL = env("FRONTEND_URL") or env("CORS_ALLOWED_ORIGINS")[0]

HISTORICAL_ITEM_TYPES = env("HISTORICAL_ITEM_TYPES")
HISTORICAL_ITEM_HAIR_TYPES = env("HISTORICAL_ITEM_HAIR_TYPES")
REPOSITORY_TYPES = env("REPOSITORY_TYPES")
CHARACTER_ITEM_TYPES = env("CHARACTER_ITEM_TYPES")
SEARCH_AUTO_SYNC = env("SEARCH_AUTO_SYNC")

APP_VERSION = env("APP_VERSION")
APP_COMMIT = env("APP_COMMIT")

SECRET_KEY = env("SECRET_KEY")
DEBUG = env("DEBUG")

# Fail fast rather than silently boot production with a publicly-known signing
# key. SECRET_KEY signs sessions and password-reset tokens, so the insecure
# default ("django-insecure…") must never reach a real deployment.
if not DEBUG and not _RUNNING_TESTS and (not SECRET_KEY or SECRET_KEY.startswith("django-insecure")):
    raise ImproperlyConfigured(
        "SECRET_KEY is unset or uses the insecure default. Set a strong, unique SECRET_KEY in production."
    )

ALLOWED_HOSTS = env("ALLOWED_HOSTS")
CORS_ALLOWED_ORIGINS = env("CORS_ALLOWED_ORIGINS")
CSRF_TRUSTED_ORIGINS = env("CSRF_TRUSTED_ORIGINS")

SESSION_COOKIE_DOMAIN = env("SESSION_COOKIE_DOMAIN")
CSRF_COOKIE_DOMAIN = env("CSRF_COOKIE_DOMAIN")
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

# Production HTTPS hardening. nginx terminates TLS and forwards the proto via
# the header above, so SSL redirect / secure cookies / HSTS are safe to enable.
# Gated off in DEBUG and tests (no TLS there). SECURE_SSL_REDIRECT and the HSTS
# max-age are env-overridable for deployments that front TLS differently.
if not DEBUG and not _RUNNING_TESTS:
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_CONTENT_TYPE_NOSNIFF = True
    SECURE_SSL_REDIRECT = env("SECURE_SSL_REDIRECT")
    SECURE_HSTS_SECONDS = env("SECURE_HSTS_SECONDS")
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True
    SECURE_HSTS_PRELOAD = True

INSTALLED_APPS = [
    "django.contrib.contenttypes",
    "django.contrib.auth",
    "django.contrib.sessions",
    "django.contrib.messages",
    "corsheaders",
    "django.contrib.staticfiles",
    "rest_framework",
    "rest_framework.authtoken",
    "djoser",
    "django_extensions",
    "tinymce",
    "django_tagulous",
    "django_filters",
    "apps.common",
    "apps.users",
    "apps.scribes",
    "apps.symbols_structure",
    "apps.annotations",
    "apps.annotation_standards",
    "apps.manuscripts",
    "apps.publications",
    "apps.pages",
    "apps.worksets",
    "apps.ml",
    "apps.datasets",
    "apps.diplomatic",
    "apps.vision",
    "apps.agents",
    "apps.learn",
    "apps.search",
    "apps.uploads",
]

MIDDLEWARE = [
    "apps.common.middleware.RequestIDMiddleware",
    # must precede CorsMiddleware, which claims every preflight itself
    "apps.annotation_standards.cors.StandardsCorsMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.locale.LocaleMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    # Must follow AuthenticationMiddleware (see class docstring): resolves the
    # real DRF-authenticated user onto request.user even for requests DRF
    # itself would never authenticate (e.g. GETs under IsAuthenticatedOrReadOnly),
    # so mail_admins error-notification emails attribute errors correctly.
    "apps.common.middleware.ResolveAuthenticatedUserMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        # Templates live in app directories only (e.g. apps/common/templates).
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

# The app runs under ASGI (uvicorn), where Django serves each sync view from a
# fresh worker thread. Persistent connections (conn_max_age > 0) are per thread,
# so they are never reused or closed there and pile up until Postgres refuses
# clients ("too many clients already"). Django's guidance for ASGI is to
# disable them and use the backend's pool instead, which also bounds the
# connection count per process. Django refuses a pool with conn_max_age > 0.
DATABASES = {
    "default": dj_database_url.config(
        conn_max_age=0,
        default=f"sqlite:///{BASE_DIR / 'local.db'}",
    ),
}
if DATABASES["default"]["ENGINE"] == "django.db.backends.postgresql":
    DATABASES["default"].setdefault("OPTIONS", {})["pool"] = {
        "min_size": env.int("DB_POOL_MIN_SIZE", default=2),
        "max_size": env.int("DB_POOL_MAX_SIZE", default=20),
    }

# Auto-switch to isolated sqlite database while running tests. The
# USE_SQLITE_FOR_TESTS check is what makes host-run pytest work: conftest.py
# sets it before django.setup(), whereas PYTEST_CURRENT_TEST is only set by
# pytest *after* settings are imported (so it alone never triggers here).
if _RUNNING_TESTS:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": str(BASE_DIR / "test.db"),
        }
    }

# Both caches are in Redis, so every API process shares them: the throttles
# count a visitor once however many workers run. `default` falls back to process
# memory while Redis is unreachable. `locks` (the cross-process search-reindex
# lock, health probes) does not: its callers handle the error themselves.
_REDIS_CACHE = {
    "LOCATION": env("CACHE_URL"),
    "OPTIONS": {"socket_connect_timeout": 1, "socket_timeout": 1},
}
CACHES = {
    "default": {"BACKEND": "apps.common.cache.FallbackRedisCache", **_REDIS_CACHE},
    "locks": {"BACKEND": "django.core.cache.backends.redis.RedisCache", **_REDIS_CACHE},
}

AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.CommonPasswordValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.NumericPasswordValidator",
    },
]

CELERY_BROKER_URL = env("CELERY_BROKER_URL")
CELERY_RESULT_BACKEND = env("CELERY_RESULT_BACKEND")
CELERY_ACCEPT_CONTENT = ["json"]
CELERY_TASK_SERIALIZER = "json"
CELERY_RESULT_SERIALIZER = "json"
# A lesson holds a worker for minutes, and anyone may start one. On their own
# queue, with their own worker, lessons cannot hold up search sync or uploads.
CELERY_TASK_ROUTES = {"apps.learn.tasks.*": {"queue": "learn"}}

# Machine learning (see apps/ml). The kill switch and the spend caps the
# inference ledger enforces before dispatch.
ML_INFERENCE_ENABLED = env("ML_INFERENCE_ENABLED")
ML_HOSTED_PROVIDERS_ENABLED = env("ML_HOSTED_PROVIDERS_ENABLED")
ML_DAILY_COST_CAP_MICROS = env("ML_DAILY_COST_CAP_MICROS")
ML_DAILY_COST_CAP_MICROS_PER_ACTOR = env("ML_DAILY_COST_CAP_MICROS_PER_ACTOR")
ML_REVIEW_LIMIT_LETTERS = env("ML_REVIEW_LIMIT_LETTERS")
ML_REVIEW_LIMIT_CHARTERS = env("ML_REVIEW_LIMIT_CHARTERS")
ML_REVIEW_LIMIT_DRAFTS = env("ML_REVIEW_LIMIT_DRAFTS")
ML_AGENT_PROVIDER = env("ML_AGENT_PROVIDER")
ML_CLAUDE_MODEL = env("ML_CLAUDE_MODEL")
ML_OPENROUTER_API_KEY = env("ML_OPENROUTER_API_KEY")
ML_OPENROUTER_MODEL = env("ML_OPENROUTER_MODEL")
ML_OPENROUTER_ALLOW_DATA_COLLECTION = env("ML_OPENROUTER_ALLOW_DATA_COLLECTION")
ML_OPENROUTER_ALLOWED_PROVIDERS = env("ML_OPENROUTER_ALLOWED_PROVIDERS")
DRF_THROTTLE_AGENT_RATE = env("DRF_THROTTLE_AGENT_RATE")
AGENT_DEADLINE_SECONDS = env("AGENT_DEADLINE_SECONDS")
ML_EMBEDDER_URL = env("ML_EMBEDDER_URL")
ML_HTR_URL = env("ML_HTR_URL")
LEARN_TUTOR_MODEL = env("LEARN_TUTOR_MODEL")
LEARN_TUTOR_EFFORT = env("LEARN_TUTOR_EFFORT")
LEARN_UPLOADS = env("LEARN_UPLOADS")
LEARN_DAILY_SESSIONS = env("LEARN_DAILY_SESSIONS")
LEARN_QUESTIONS_PER_SESSION = env("LEARN_QUESTIONS_PER_SESSION")
LEARN_STORAGE_DIR = env("LEARN_STORAGE_DIR")
LEARN_RETENTION_DAYS = env("LEARN_RETENTION_DAYS")
LEARN_TIME_LIMIT = env("LEARN_TIME_LIMIT")
DRF_THROTTLE_LEARN_RATE = env("DRF_THROTTLE_LEARN_RATE")
DRF_THROTTLE_ASSIST_RATE = env("DRF_THROTTLE_ASSIST_RATE")

LANGUAGE_CODE = "en-us"
LANGUAGES = [("en", "English"), ("fr", "French"), ("de", "German")]
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ("rest_framework.authentication.TokenAuthentication",),
    "DEFAULT_PERMISSION_CLASSES": ("rest_framework.permissions.IsAuthenticatedOrReadOnly",),
    "DEFAULT_THROTTLE_CLASSES": ()
    if DEBUG
    else (
        "apps.common.throttling.VisitorRateThrottle",
        "apps.common.throttling.AccountRateThrottle",
    ),
    "DEFAULT_THROTTLE_RATES": {}
    if DEBUG
    else {
        "anon": env("DRF_THROTTLE_ANON_RATE"),
        "user": env("DRF_THROTTLE_USER_RATE"),
    },
    # Appending proxy hops in front of Django. Leave unset until the live chain is
    # measured: too low and every visitor shares one bucket.
    "NUM_PROXIES": env("DRF_NUM_PROXIES"),
    "DEFAULT_PAGINATION_CLASS": "apps.common.pagination.BoundedLimitOffsetPagination",
    "PAGE_SIZE": 20,
    # ProtectedError → 409 (a PROTECT-blocked delete is a conflict, not a 500).
    "EXCEPTION_HANDLER": "apps.common.exceptions.drf_exception_handler",
}

# No project-level static directory: collectstatic gathers app and third-party
# (DRF, tinymce) assets into STATIC_ROOT.
STATIC_URL = "static/"
MEDIA_URL = "media/"
MEDIA_ROOT = "storage/media/"
STATIC_ROOT = BASE_DIR / "storage/staticfiles"
FILE_UPLOAD_DIRECTORY_PERMISSIONS = 0o755
FILE_UPLOAD_PERMISSIONS = 0o644

STORAGES = {
    "default": {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
    },
    "staticfiles": {
        "BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage",
    },
}

# Email — SMTP for outgoing mail, ADMINS for the mail_admins logging handler
# below (uncaught view exceptions get emailed to these addresses, full
# traceback and request metadata included). Defaults to the console backend
# so local dev prints mail to stdout instead of requiring real SMTP
# credentials.
ADMINS = env("ADMIN_EMAILS")
SERVER_EMAIL = env("SERVER_EMAIL")
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL")
# Django 7.0 drops the flat EMAIL_* settings for MAILERS, and 6.1 already warns
# on each one. The environment variable names are deliberately unchanged, so no
# deployment has to be touched — only the shape Django reads them into.
# Defining MAILERS alongside any deprecated EMAIL_* raises ImproperlyConfigured,
# so this is all-or-nothing. EMAIL_SUBJECT_PREFIX is not deprecated and stays.
_EMAIL_BACKEND = env("EMAIL_BACKEND")
MAILERS: dict[str, dict] = {"default": {"BACKEND": _EMAIL_BACKEND}}

# Only the SMTP backend accepts connection options; console/file/locmem reject
# them, and the shipped default is the console backend.
if _EMAIL_BACKEND.endswith("smtp.EmailBackend"):
    MAILERS["default"]["OPTIONS"] = {
        "host": env("EMAIL_HOST"),
        "port": env("EMAIL_PORT"),
        "username": env("EMAIL_HOST_USER"),
        "password": env("EMAIL_HOST_PASSWORD"),
        "use_tls": env("EMAIL_USE_TLS"),
        # smtplib blocks with no timeout by default, and logging.Handler.handle
        # holds a per-handler lock — one stalled SMTP server would block every
        # thread that hits an error.
        "timeout": env("EMAIL_TIMEOUT"),
    }
# mail_admins()/mail_managers() prefix every subject with this; default is
# literally "[Django] " which tells you nothing when you run more than one
# Django site.
EMAIL_SUBJECT_PREFIX = f"[{SITE_NAME}] "

# LOG_FORMAT=json switches to the JSON formatter.
LOG_FORMAT = env("LOG_FORMAT", default="text")

# Opt-in size-rotated file logging alongside the console stream. The Dockerfile
# creates /var/log/app owned by the app user, so this needs no per-environment
# provisioning; outside a container it usually isn't writable, so degrade to
# console rather than take down django.setup() over an optional feature.
LOG_FILE_PATH = "/var/log/app/app.log"
_FILE_LOGGING_ENABLED = env("LOG_IN_FILE")
if _FILE_LOGGING_ENABLED:
    try:
        os.makedirs(os.path.dirname(LOG_FILE_PATH), exist_ok=True)
    except OSError as exc:
        print(f"LOG_IN_FILE is set but {LOG_FILE_PATH} is unusable ({exc}); logging to console only", file=sys.stderr)
        _FILE_LOGGING_ENABLED = False

_log_handlers = ["console", "file"] if _FILE_LOGGING_ENABLED else ["console"]

_text_format = "%(asctime)s %(levelname)s [%(request_id)s] %(name)s %(message)s"
_json_format = "%(asctime)s %(levelname)s %(name)s %(request_id)s %(message)s %(filename)s %(lineno)d"

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "filters": {
        "request_id": {"()": "apps.common.middleware.get_request_id_filter"},
    },
    "formatters": {
        "text": {"format": _text_format},
        "json": {
            "()": "pythonjsonlogger.json.JsonFormatter",
            "format": _json_format,
        },
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "json" if LOG_FORMAT == "json" else "text",
            "filters": ["request_id"],
        },
        **(
            {
                "file": {
                    "class": "logging.handlers.RotatingFileHandler",
                    "filename": LOG_FILE_PATH,
                    "maxBytes": 10 * 1024 * 1024,  # 10 MB per file
                    "backupCount": 5,
                    # Open on first record: an existing-but-unwritable file then
                    # degrades to a stderr handleError instead of failing boot.
                    "delay": True,
                    "formatter": "json" if LOG_FORMAT == "json" else "text",
                    "filters": ["request_id"],
                }
            }
            if _FILE_LOGGING_ENABLED
            else {}
        ),
        # Emails ADMINS the traceback + request metadata (path, headers,
        # GET/POST, user) for uncaught view exceptions, regardless of DEBUG.
        # Send failures are swallowed (fail_silently, Django default) so a
        # broken SMTP config can't take down error handling.
        "mail_admins": {
            "level": "ERROR",
            "class": "apps.common.error_notifications.AdminNotificationEmailHandler",
            "include_html": True,
            "reporter_class": "apps.common.error_notifications.AdminNotificationReporter",
        },
    },
    "loggers": {
        "django": {
            "handlers": _log_handlers,
            "level": "INFO",
        },
        # Declared explicitly (rather than left to Django's merged defaults)
        # so it's clear uncaught request exceptions both log to console and
        # email ADMINS. propagate=False avoids a duplicate console line via
        # the "django" logger above.
        "django.request": {
            "handlers": _log_handlers + ["mail_admins"],
            "level": "ERROR",
            "propagate": False,
        },
        # Application logs live under the `apps.*` namespace. Without this they
        # propagate to the unconfigured root logger and fall back to Python's
        # lastResort handler (stderr, WARNING+, no request_id/formatter).
        # mail_admins here also covers logger.exception() calls made outside
        # the request cycle (e.g. search reindexing, Celery tasks).
        "apps": {
            "handlers": _log_handlers + ["mail_admins"],
            "level": env("APP_LOG_LEVEL"),
            "propagate": False,
        },
    },
}

SERIALIZATION_MODULES = {
    "xml": "django_tagulous.serializers.xml_serializer",
    "json": "django_tagulous.serializers.json",
    "python": "django_tagulous.serializers.python",
    "yaml": "django_tagulous.serializers.pyyaml",
}

MEILISEARCH_URL = env("MEILISEARCH_URL")
MEILISEARCH_API_KEY = env("MEILISEARCH_API_KEY")
MEILISEARCH_INDEX_PREFIX = env("MEILISEARCH_INDEX_PREFIX")
IIIF_HOST = env("IIIF_HOST")
IIIF_INTERNAL_HOST = env("IIIF_INTERNAL_HOST") or IIIF_HOST

# Chunked image uploads (apps.uploads). The tmp dir lives OUTSIDE MEDIA_ROOT
# on purpose: SIPI serves MEDIA_ROOT by literal path, and a partial chunk file
# must never be servable.
UPLOADS_MAX_BYTES = env("UPLOADS_MAX_BYTES")
UPLOADS_CHUNK_SIZE = env("UPLOADS_CHUNK_SIZE")
UPLOADS_TMP_DIR = env("UPLOADS_TMP_DIR")
UPLOADS_SIPI_BASE_URL = env("UPLOADS_SIPI_BASE_URL") or IIIF_HOST
UPLOADS_STALE_AFTER_DAYS = env("UPLOADS_STALE_AFTER_DAYS")
UPLOADS_INGEST_TIME_LIMIT = env("UPLOADS_INGEST_TIME_LIMIT")

BRANDING_LOGO_STALE_AFTER_HOURS = env("BRANDING_LOGO_STALE_AFTER_HOURS")

# Rendering only: djiiif 2 takes the image server from IIIF_HOST, not the profile.
IIIF_PROFILES = {
    "thumbnail": {
        "region": "full",
        "size": "150,",
        "rotation": "0",
        "quality": "default",
        "format": "jpg",
    }
}

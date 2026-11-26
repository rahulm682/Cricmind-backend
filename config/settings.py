"""
Django settings for the CricMind backend.

Everything environment-specific is read from environment variables (see
``.env.example`` for the full list). Production defaults are secure; set
``DEBUG=True`` locally to relax them.
"""

import os
import sys
import warnings
from datetime import timedelta
from pathlib import Path

import dj_database_url
from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent.parent


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def env_bool(name: str, default: bool = False) -> bool:
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


def env_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


def env_list(name: str, default=None) -> list:
    raw = os.environ.get(name, "")
    items = [item.strip() for item in raw.split(",") if item.strip()]
    return items or list(default or [])


# --------------------------------------------------------------------------- #
# Core
# --------------------------------------------------------------------------- #
DEBUG = env_bool("DEBUG", False)
TESTING = "test" in sys.argv

SECRET_KEY = os.environ.get("SECRET_KEY")
if not SECRET_KEY:
    if DEBUG or TESTING:
        SECRET_KEY = "insecure-dev-only-key-do-not-use-in-production"
    else:
        raise ImproperlyConfigured(
            "The SECRET_KEY environment variable is required when DEBUG is off."
        )

ALLOWED_HOSTS = env_list(
    "ALLOWED_HOSTS",
    default=["0.0.0.0", "localhost", "127.0.0.1", ".onrender.com"],
)
for _host in (os.environ.get("RENDER_EXTERNAL_HOSTNAME"), "localhost", "127.0.0.1"):  # loopback: container health checks
    if _host and _host not in ALLOWED_HOSTS:
        ALLOWED_HOSTS.append(_host)

# URL prefix of the Django admin. Change it in production to reduce scanner noise.
ADMIN_URL = os.environ.get("ADMIN_URL", "admin/").lstrip("/")
if not ADMIN_URL.endswith("/"):
    ADMIN_URL += "/"

ENABLE_API_DOCS = env_bool("ENABLE_API_DOCS", DEBUG)


# --------------------------------------------------------------------------- #
# Applications / middleware
# --------------------------------------------------------------------------- #
INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.postgres",
    "corsheaders",
    # third party
    "rest_framework",
    "rest_framework_simplejwt.token_blacklist",
    "drf_spectacular",
    # local
    "cricket",
]

MIDDLEWARE = [
    "cricket.middleware.RequestIDMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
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

WSGI_APPLICATION = "config.wsgi.application"


# --------------------------------------------------------------------------- #
# Database
# --------------------------------------------------------------------------- #
DATABASE_URL = os.environ.get("DATABASE_URL")

DATABASES = {
    "default": dj_database_url.config(
        default=DATABASE_URL,
        conn_max_age=600,
        conn_health_checks=True,
        ssl_require=env_bool("DB_SSL_REQUIRE", False),
    )
}

# The AI agent executes LLM-generated SQL. It MUST use a separate, read-only
# Postgres role that can only SELECT from the vw_* views (create it with
# `python manage.py setup_agent_role`). Never point this at the main DB user in
# production.
AGENT_DATABASE_URL = os.environ.get("AGENT_DATABASE_URL")

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"


# --------------------------------------------------------------------------- #
# Cache (Redis when REDIS_URL is set, in-process memory otherwise)
# --------------------------------------------------------------------------- #
REDIS_URL = os.environ.get("REDIS_URL")

if REDIS_URL:
    CACHES = {
        "default": {
            # Subclass that degrades to cache-misses instead of raising when
            # Redis is down, so a cache outage never takes the API down.
            "BACKEND": "cricket.cache_backend.ResilientRedisCache",
            "LOCATION": REDIS_URL,
            "KEY_PREFIX": "cricmind",
            "TIMEOUT": 300,
            "OPTIONS": {
                "socket_connect_timeout": 2,
                "socket_timeout": 2,
            },
        }
    }
else:
    CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            "LOCATION": "cricmind-local",
        }
    }


# --------------------------------------------------------------------------- #
# Auth / JWT / DRF
# --------------------------------------------------------------------------- #
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=env_int("JWT_ACCESS_MINUTES", 60)),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=env_int("JWT_REFRESH_DAYS", 7)),
    # Every refresh hands out a NEW refresh token and blacklists the old one.
    "ROTATE_REFRESH_TOKENS": env_bool("JWT_ROTATE_REFRESH", True),
    "BLACKLIST_AFTER_ROTATION": True,
    "AUTH_HEADER_TYPES": ("Bearer",),
}

_renderers = ["rest_framework.renderers.JSONRenderer"]
if DEBUG:
    _renderers.append("rest_framework.renderers.BrowsableAPIRenderer")

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": (
        "rest_framework_simplejwt.authentication.JWTAuthentication",
    ),
    "DEFAULT_RENDERER_CLASSES": _renderers,
    "DEFAULT_PARSER_CLASSES": ["rest_framework.parsers.JSONParser"],
    "DEFAULT_THROTTLE_CLASSES": [
        "rest_framework.throttling.AnonRateThrottle",
        "rest_framework.throttling.UserRateThrottle",
    ],
    "DEFAULT_THROTTLE_RATES": {
        "anon": "120/min",
        "user": "300/min",
        # per-user LLM limits (each request costs 3-4 provider calls)
        "ask_ai_burst": "6/min",
        "ask_ai_daily": "100/day",
        # per-IP limits on public endpoints
        "register": "5/min",
        "login": "10/min",
        "refresh": "30/min",
        "news": "30/min",
        "live_matches": "30/min",
        "player": "60/min",
        # per-user limits
        "chat": "60/min",
        "feedback": "30/min",
    },
    # Number of reverse proxies in front of the app (Render = 1). Needed so the
    # throttle sees the real client IP instead of the proxy's or a spoofed one.
    "NUM_PROXIES": env_int("NUM_PROXIES", 1) if not DEBUG else None,
    "EXCEPTION_HANDLER": "cricket.exceptions.api_exception_handler",
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
}

SPECTACULAR_SETTINGS = {
    "TITLE": "CricMind API",
    "DESCRIPTION": "Backend for the CricMind IPL analytics assistant.",
    "VERSION": "1.0.0",
    "SERVE_INCLUDE_SCHEMA": False,
}


# --------------------------------------------------------------------------- #
# CORS / CSRF / HTTPS
# --------------------------------------------------------------------------- #
_dev_origins = [
    "http://localhost:3000",
    "http://127.0.0.1:3000",
    "http://localhost:5173",
    "http://127.0.0.1:5173",
]
CORS_ALLOWED_ORIGINS = env_list("CORS_ALLOWED_ORIGINS", default=_dev_origins if DEBUG else [])
CORS_ALLOW_CREDENTIALS = False  # JWT travels in the Authorization header
CORS_EXPOSE_HEADERS = ["X-Total-Count", "X-Request-ID"]
CSRF_TRUSTED_ORIGINS = env_list("CSRF_TRUSTED_ORIGINS")

if not DEBUG and not TESTING and not CORS_ALLOWED_ORIGINS:
    warnings.warn(
        "CORS_ALLOWED_ORIGINS is empty: browsers will block your frontend. "
        "Set it to a comma-separated list, e.g. https://cricmind.vercel.app",
        stacklevel=1,
    )

SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT = env_bool("SECURE_SSL_REDIRECT", not (DEBUG or TESTING))
SECURE_REDIRECT_EXEMPT = [r"^health/$", r"^ready/$"]  # platform health checks use plain HTTP
SESSION_COOKIE_SECURE = not (DEBUG or TESTING)
CSRF_COOKIE_SECURE = not (DEBUG or TESTING)
SECURE_HSTS_SECONDS = env_int("SECURE_HSTS_SECONDS", 0 if (DEBUG or TESTING) else 86400)
SECURE_HSTS_INCLUDE_SUBDOMAINS = env_bool("SECURE_HSTS_INCLUDE_SUBDOMAINS", False)
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"


# --------------------------------------------------------------------------- #
# i18n / static files
# --------------------------------------------------------------------------- #
LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = os.path.join(BASE_DIR, "staticfiles")
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {
        "BACKEND": (
            "whitenoise.storage.CompressedStaticFilesStorage"
            if (DEBUG or TESTING)
            else "whitenoise.storage.CompressedManifestStaticFilesStorage"
        )
    },
}


# --------------------------------------------------------------------------- #
# AI / LLM configuration
# --------------------------------------------------------------------------- #
GROQ_API_KEY = os.environ.get("GROQ_API_KEY")
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY")
GROQ_MODEL = os.environ.get("GROQ_MODEL", "llama-3.3-70b-versatile")
EMBEDDING_MODEL = os.environ.get("EMBEDDING_MODEL", "gemini-embedding-001")
EMBEDDING_DIMENSIONS = 768  # must match the VectorField dimensions in models.py

LLM_TIMEOUT_SECONDS = env_float("LLM_TIMEOUT_SECONDS", 30.0)
AGENT_MAX_ITERATIONS = env_int("AGENT_MAX_ITERATIONS", 5)
AGENT_MAX_SECONDS = env_float("AGENT_MAX_SECONDS", 60.0)
AGENT_VERBOSE = env_bool("AGENT_VERBOSE", DEBUG)

# Semantic cache
SEMANTIC_CACHE_MAX_DISTANCE = env_float("SEMANTIC_CACHE_MAX_DISTANCE", 0.10)
SEMANTIC_CACHE_TTL_DAYS = env_int("SEMANTIC_CACHE_TTL_DAYS", 7)

# Hard daily ceiling on fresh (non-cached) LLM generations across ALL users.
# Protects your provider bill/quota from abuse. 0 disables the ceiling.
AI_GLOBAL_DAILY_LIMIT = env_int("AI_GLOBAL_DAILY_LIMIT", 2000)

# Return the generated SQL to API clients (leaks schema; keep off in production).
EXPOSE_SQL = env_bool("EXPOSE_SQL", DEBUG)

# External data providers
CRICAPI_KEY = os.environ.get("CRICAPI_KEY")
NEWS_API_KEY = os.environ.get("NEWS_API_KEY")
NEWS_PROVIDER = os.environ.get("NEWS_PROVIDER", "gnews")
LIVE_MATCHES_CACHE_SECONDS = env_int("LIVE_MATCHES_CACHE_SECONDS", 45)
NEWS_CACHE_SECONDS = env_int("NEWS_CACHE_SECONDS", 3600)


# --------------------------------------------------------------------------- #
# Logging
# --------------------------------------------------------------------------- #
LOG_LEVEL = os.environ.get("LOG_LEVEL", "INFO").upper()
LOG_JSON = env_bool("LOG_JSON", not DEBUG)

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "filters": {
        "request_id": {"()": "cricket.middleware.RequestIDFilter"},
    },
    "formatters": {
        "verbose": {
            "format": "{levelname} {asctime} [{request_id}] {name} - {message}",
            "style": "{",
        },
        "json": {"()": "cricket.middleware.JsonFormatter"},
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "json" if LOG_JSON else "verbose",
            "filters": ["request_id"],
        },
    },
    "root": {"handlers": ["console"], "level": LOG_LEVEL},
    "loggers": {
        "django": {"handlers": ["console"], "level": LOG_LEVEL, "propagate": False},
        # These log full request URLs (which can contain API keys) at INFO.
        "httpx": {"level": "WARNING"},
        "httpcore": {"level": "WARNING"},
        "urllib3": {"level": "WARNING"},
    },
}


# --------------------------------------------------------------------------- #
# Error tracking (optional)
# --------------------------------------------------------------------------- #
SENTRY_DSN = os.environ.get("SENTRY_DSN")
if SENTRY_DSN and not TESTING:
    try:
        import sentry_sdk
        from sentry_sdk.integrations.django import DjangoIntegration

        sentry_sdk.init(
            dsn=SENTRY_DSN,
            integrations=[DjangoIntegration()],
            traces_sample_rate=env_float("SENTRY_TRACES_SAMPLE_RATE", 0.0),
            send_default_pii=False,
            environment=os.environ.get("SENTRY_ENVIRONMENT", "development" if DEBUG else "production"),
        )
    except ImportError:  # pragma: no cover
        warnings.warn("SENTRY_DSN is set but sentry-sdk is not installed.", stacklevel=1)

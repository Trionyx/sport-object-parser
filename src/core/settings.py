from __future__ import annotations

import os
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent.parent.parent

APP_ENV = os.getenv("APP_ENV", "dev")
DEBUG = APP_ENV == "dev"

SECRET_KEY = os.getenv("SECRET_KEY")
if not SECRET_KEY:
    if DEBUG:
        SECRET_KEY = "dev-secret-key"
    else:
        raise RuntimeError("SECRET_KEY must be set when APP_ENV is not 'dev'")

_allowed_hosts = [h.strip() for h in os.getenv("ALLOWED_HOSTS", "").split(",") if h.strip()]
if not _allowed_hosts:
    if DEBUG:
        _allowed_hosts = ["localhost", "127.0.0.1"]
    else:
        raise RuntimeError("ALLOWED_HOSTS must be set when APP_ENV is not 'dev'")
ALLOWED_HOSTS: list[str] = _allowed_hosts

INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.staticfiles",
    "rest_framework",
    "drf_spectacular",
    "core",
    "integrations.ai",
    "domain.sports",
    "domain.accommodations",
    "integrations.customer",
]

MIDDLEWARE = [
    "core.middleware.request_id.RequestIdMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "core.auth.TokenAuthMiddleware",
    "core.rate_limit.RateLimitMiddleware",
]

ROOT_URLCONF = "core.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
            ],
        },
    }
]

WSGI_APPLICATION = "core.wsgi.application"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.getenv("POSTGRES_DB", "sport_objects"),
        "USER": os.getenv("POSTGRES_USER", "postgres"),
        "PASSWORD": os.getenv("POSTGRES_PASSWORD", "postgres"),
        "HOST": os.getenv("POSTGRES_HOST", "db"),
        "PORT": os.getenv("POSTGRES_PORT", "5432"),
    }
}

STATIC_URL = "/static/"

REST_FRAMEWORK = {
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "EXCEPTION_HANDLER": "core.errors.drf_exception_handler_with_unified_error",
}

SPECTACULAR_SETTINGS = {
    "TITLE": "Sport Object Parser API",
    "DESCRIPTION": """
    API-only backend that lists legacy sports objects and accommodations and exposes enrichment results.
    
    This page is an interactive API console. You can make requests directly from here.
    
    ## How to use
    1. Click the "Authorize" button at the top-right.
    2. Enter your token.
       Then click "Authorize" and close the dialog. The token will be remembered on reload.
    3. Expand an endpoint, click "Try it out", fill parameters if needed, and press "Execute".
    
    ## What you can query now
    - `/api/sport-objects` — list sport objects with filters & pagination. Each item includes `contacts_by_source` grouped by `legacy_db` (and later `business_data_api` and `ai`).
    - `/api/accommodations` — list imported accommodations.
    
    Notes:
    - Contacts are grouped and sorted by confidence (highest first). Fields include `name`, `title`, `note`, `kind`, `value`, `confidence`, `source_url`, `fetched_at`.
    - Rate limit is 60 requests/min per token. Exceeding returns 429.
    - Errors follow a unified JSON schema with `code`, `message`, optional `details`, and `correlation_id`.
    """,
    "VERSION": "0.1.0",
    "SERVE_INCLUDE_SCHEMA": False,
    "COMPONENT_SPLIT_REQUEST": True,
    "SCHEMA_PATH_PREFIX": "/",
    "AUTHENTICATION_WHITELIST": [],
    "SCHEMA_CACHE_TIMEOUT": 0,
    "SECURITY": [
        {
            "TokenAuth": []
        }
    ],
    "SECURITY_SCHEMES": {
        "TokenAuth": {
            "type": "apiKey",
            "in": "header",
            "name": "Authorization",
            "description": "API Token. Accepted formats: 'Token <token>', 'Bearer <token>', or '<token>'",
        }
    },
    # Ensure securitySchemes are present in components even if not inferred automatically
    "APPEND_COMPONENTS": {
        "securitySchemes": {
            "TokenAuth": {
                "type": "apiKey",
                "in": "header",
                "name": "Authorization",
                "description": "API Token. Accepted formats: 'Token <token>', 'Bearer <token>', or '<token>'",
            }
        }
    },
    "SWAGGER_UI_SETTINGS": {
        # Keep the entered Authorization token across page reloads
        "persistAuthorization": True,
        # Nice to have: show request durations in the UI
        "displayRequestDuration": True,
    },
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"



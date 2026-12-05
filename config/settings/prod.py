"""Production settings (Ubuntu + Nginx + Gunicorn/Uvicorn)."""
from .base import *  # noqa: F401,F403
from .base import env

DEBUG = False

if not ALLOWED_HOSTS:  # noqa: F405
    raise RuntimeError("DJANGO_ALLOWED_HOSTS must be set in production.")
# Rate limits need a cache shared by every app process. Without Redis, use the
# database (its table is created by `manage.py migrate`, see apps/common/management/commands/migrate.py).
if "LocMemCache" in CACHES["default"]["BACKEND"]:  # noqa: F405
    CACHES = {  # noqa: F405
        "default": {
            "BACKEND": "django.core.cache.backends.db.DatabaseCache",
            "LOCATION": "django_cache",
            "TIMEOUT": 300,
        }
    }
if CELERY_TASK_ALWAYS_EAGER:  # noqa: F405
    raise RuntimeError("CELERY_TASK_ALWAYS_EAGER must be False in production.")

# HTTPS is terminated at Nginx.
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT = env.bool("DJANGO_SECURE_SSL_REDIRECT", default=True)
SECURE_HSTS_SECONDS = env.int("DJANGO_SECURE_HSTS_SECONDS", default=31536000)
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_HSTS_PRELOAD = True
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SESSION_COOKIE_HTTPONLY = True
X_FRAME_OPTIONS = "DENY"
CSRF_TRUSTED_ORIGINS = env.list("DJANGO_CSRF_TRUSTED_ORIGINS", default=[])

# Static files. WhiteNoise serves them from inside Django, so no Nginx is needed.
# DJANGO_STATIC_MANIFEST=True: hashed file names and long caching, but `collectstatic` MUST
# run before the app starts (pages error otherwise). Leave it off on hosts that only run
# `pip install` + the server (e.g. Talksasa): files are then served straight from the apps.
if env.bool("DJANGO_STATIC_MANIFEST", default=False):
    _static_backend = "whitenoise.storage.CompressedManifestStaticFilesStorage"
else:
    _static_backend = "django.contrib.staticfiles.storage.StaticFilesStorage"
    WHITENOISE_USE_FINDERS = True
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": _static_backend},
}

EMAIL_BACKEND = env(
    "DJANGO_EMAIL_BACKEND", default="django.core.mail.backends.smtp.EmailBackend"
)

# Sandbox payments move no real money, so production always turns them off,
# whatever SANDBOX_PAYMENTS_ENABLED says. ALLOW_SANDBOX_IN_PRODUCTION=True keeps
# them on, only for a private test server that no real users can reach.
if not env.bool("ALLOW_SANDBOX_IN_PRODUCTION", default=False):
    SANDBOX_PAYMENTS_ENABLED = False

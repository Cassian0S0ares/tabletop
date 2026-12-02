"""Configuração usada nos testes: isolada do .env (nunca toca o banco remoto)."""

import os
import tempfile
from pathlib import Path

import dj_database_url

os.environ.setdefault("DJANGO_DEBUG", "true")
os.environ["DJANGO_SECRET_KEY"] = "test-key"

from .settings import *  # noqa: E402,F403

# SQLite em memória por padrão. Para rodar contra PostgreSQL, defina TEST_DATABASE_URL.
DATABASES = {
    "default": dj_database_url.parse(os.environ.get("TEST_DATABASE_URL", "sqlite://:memory:"))
}
CHANNEL_LAYERS = {"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}}
CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
STORAGES["staticfiles"] = {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"}  # noqa: F405

MEDIA_ROOT = Path(tempfile.mkdtemp(prefix="tabletop-test-media-"))

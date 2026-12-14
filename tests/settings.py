"""Test settings: the example project with an in-memory database."""

from __future__ import annotations

from example.settings import *  # noqa: F403

DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}}
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]

TEMPLATES[0]["DIRS"] = [BASE_DIR / "example" / "templates", BASE_DIR / "tests" / "templates"]  # noqa: F405

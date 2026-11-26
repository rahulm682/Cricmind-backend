"""Helpers for caching data that only changes when new matches are ingested."""
import hashlib
import time

from django.core.cache import cache

_VERSION_KEY = "cricket:data_version"


def data_version() -> int:
    """Bumped after every materialized-view refresh so cached stats go stale at once."""
    return cache.get(_VERSION_KEY) or 1


def bump_data_version() -> int:
    version = int(time.time())
    cache.set(_VERSION_KEY, version, None)
    return version


def short_hash(value: str) -> str:
    """Stable, key-safe digest for user-supplied cache key parts."""
    return hashlib.sha1(value.encode("utf-8")).hexdigest()[:20]


def escape_like(value: str) -> str:
    """Escape %, _ and \\ so user input can't act as SQL LIKE wildcards."""
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")

"""A Redis cache that degrades gracefully.

Django's stock RedisCache raises when Redis is unreachable, which would turn a
cache outage into API-wide 500s (DRF throttling also lives in the cache). This
subclass logs and behaves like a cache miss instead.
"""
import logging

from django.core.cache.backends.redis import RedisCache
from redis.exceptions import RedisError

logger = logging.getLogger(__name__)


def _guard(name, fallback):
    original = getattr(RedisCache, name)

    def wrapper(self, *args, **kwargs):
        try:
            return original(self, *args, **kwargs)
        except (RedisError, OSError) as exc:
            logger.warning("Redis cache '%s' failed (%s); continuing without cache.", name, type(exc).__name__)
            return fallback() if callable(fallback) else fallback

    wrapper.__name__ = name
    return wrapper


class ResilientRedisCache(RedisCache):
    def get(self, key, default=None, version=None):
        try:
            return super().get(key, default, version)
        except (RedisError, OSError) as exc:
            logger.warning("Redis cache 'get' failed (%s); treating as miss.", type(exc).__name__)
            return default

    set = _guard("set", None)
    add = _guard("add", False)
    delete = _guard("delete", False)
    incr = _guard("incr", None)
    touch = _guard("touch", False)
    has_key = _guard("has_key", False)
    get_many = _guard("get_many", dict)
    set_many = _guard("set_many", list)

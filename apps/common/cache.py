"""The site's default cache: Redis, shared by every API process."""

from collections.abc import Callable
from functools import cache
import logging
from typing import Any

from django.core.cache.backends.locmem import LocMemCache
from django.core.cache.backends.redis import RedisCache, RedisCacheClient
from django.utils.functional import cached_property
from redis.exceptions import RedisError

logger = logging.getLogger(__name__)


@cache
def _shared_client(servers: tuple[str, ...], options: tuple[tuple[str, Any], ...]) -> RedisCacheClient:
    return RedisCacheClient(servers, **dict(options))


class FallbackRedisCache(RedisCache):
    """Redis, or this process's own memory while Redis is unreachable.

    DRF's throttles read and write this cache on every request, so an error
    here would turn a Redis outage, or a wrong `CACHE_URL`, into a 500 on the
    whole API.

    Under ASGI, Django builds a new cache object for each request and never
    closes it. They share one client, so the process keeps one connection pool.
    """

    def __init__(self, server: str, params: dict[str, Any]) -> None:
        super().__init__(server, params)
        self._fallback = LocMemCache("redis-fallback", params)

    @cached_property
    def _cache(self) -> RedisCacheClient:
        return _shared_client(tuple(self._servers), tuple(self._options.items()))


def _with_fallback(name: str) -> Callable[..., Any]:
    redis_method = getattr(RedisCache, name)

    def method(self: FallbackRedisCache, *args: Any, **kwargs: Any) -> Any:
        try:
            return redis_method(self, *args, **kwargs)
        except RedisError as exc:
            logger.warning("Redis cache unavailable, using process memory: %s", exc)
            return getattr(self._fallback, name)(*args, **kwargs)

    return method


for _name in (
    "add",
    "get",
    "set",
    "touch",
    "delete",
    "get_many",
    "has_key",
    "incr",
    "set_many",
    "delete_many",
    "clear",
):
    setattr(FallbackRedisCache, _name, _with_fallback(_name))

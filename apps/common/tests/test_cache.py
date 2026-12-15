from django.core.cache.backends.redis import RedisCache
import pytest
from redis.exceptions import ConnectionError as RedisConnectionError

from apps.common.cache import FallbackRedisCache

# Nothing listens on port 1, so every call is refused at once.
UNREACHABLE = "redis://127.0.0.1:1/1"


@pytest.fixture
def cache():
    backend = FallbackRedisCache(UNREACHABLE, {"OPTIONS": {"socket_connect_timeout": 1}})
    yield backend
    backend._fallback.clear()


def test_keeps_working_in_memory_while_redis_is_unreachable(cache):
    cache.set("a", [1.5], timeout=60)
    cache.set_many({"b": 2})

    assert cache.get("a") == [1.5]
    assert cache.get_many(["a", "b"]) == {"a": [1.5], "b": 2}
    assert cache.add("a", "other") is False
    assert cache.incr("b") == 3
    assert "b" in cache
    assert cache.delete("a") is True
    assert cache.get("a", "gone") == "gone"


def test_overrides_every_operation_of_the_redis_backend():
    operations = {name for name in vars(RedisCache) if not name.startswith("_")} - {"get_backend_timeout"}

    assert all(getattr(FallbackRedisCache, name) is not getattr(RedisCache, name) for name in operations)


def test_reads_redis_when_it_answers(monkeypatch):
    class Client:
        def get(self, key, default):
            return f"redis:{key}"

    backend = FallbackRedisCache(UNREACHABLE, {})
    monkeypatch.setattr(backend, "_cache", Client(), raising=False)

    assert backend.get("a") == "redis::1:a"


def test_reads_redis_again_once_it_is_back(cache, monkeypatch):
    cache.set("a", "memory")

    class Client:
        failing = True

        def get(self, key, default):
            if self.failing:
                raise RedisConnectionError("down")
            return "redis"

    client = Client()
    monkeypatch.setattr(cache, "_cache", client, raising=False)
    assert cache.get("a") == "memory"
    client.failing = False
    assert cache.get("a") == "redis"


def test_every_instance_uses_the_same_connections():
    # Django builds an instance per request; a pool each would leak its sockets.
    params = {"OPTIONS": {"socket_timeout": 1}}

    assert FallbackRedisCache(UNREACHABLE, params)._cache is FallbackRedisCache(UNREACHABLE, params)._cache

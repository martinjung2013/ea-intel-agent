"""캐시/상태 저장소 추상화. REDIS_URL이 있으면 Redis, 없으면 프로세스 내 메모리."""
import time
from typing import Protocol

from app.config import get_settings


class Cache(Protocol):
    async def get(self, key: str) -> str | None: ...
    async def set(self, key: str, value: str, ttl: int | None = None) -> None: ...
    async def sadd_new(self, key: str, member: str) -> bool: ...
    async def delete(self, key: str) -> None: ...
    async def expire(self, key: str, ttl: int) -> bool: ...
    async def incr(self, key: str, ttl: int) -> int: ...
    async def ping(self) -> bool: ...


class MemoryCache:
    def __init__(self) -> None:
        self._kv: dict[str, tuple[str, float | None]] = {}
        self._sets: dict[str, set[str]] = {}

    async def get(self, key: str) -> str | None:
        v = self._kv.get(key)
        if v is None:
            return None
        if v[1] is not None and v[1] < time.time():
            self._kv.pop(key, None)
            return None
        return v[0]

    async def set(self, key: str, value: str, ttl: int | None = None) -> None:
        self._kv[key] = (value, time.time() + ttl if ttl else None)

    async def sadd_new(self, key: str, member: str) -> bool:
        s = self._sets.setdefault(key, set())
        if member in s:
            return False
        s.add(member)
        return True

    async def delete(self, key: str) -> None:
        self._kv.pop(key, None)

    async def expire(self, key: str, ttl: int) -> bool:
        cur = await self.get(key)
        if cur is None:
            return False
        self._kv[key] = (cur, time.time() + ttl)
        return True

    async def incr(self, key: str, ttl: int) -> int:
        """카운터 증가. 최초 생성 시에만 TTL 부여(고정 윈도우)."""
        cur = self._kv.get(key)
        if cur is None or (cur[1] is not None and cur[1] < time.time()):
            self._kv[key] = ("1", time.time() + ttl)
            return 1
        n = int(cur[0]) + 1
        self._kv[key] = (str(n), cur[1])
        return n

    async def ping(self) -> bool:
        return True


class RedisCache:
    def __init__(self, url: str) -> None:
        from redis.asyncio import Redis

        self._r = Redis.from_url(url, decode_responses=True)

    async def get(self, key: str) -> str | None:
        return await self._r.get(key)

    async def set(self, key: str, value: str, ttl: int | None = None) -> None:
        await self._r.set(key, value, ex=ttl)

    async def sadd_new(self, key: str, member: str) -> bool:
        return bool(await self._r.sadd(key, member))

    async def delete(self, key: str) -> None:
        await self._r.delete(key)

    async def expire(self, key: str, ttl: int) -> bool:
        return bool(await self._r.expire(key, ttl))

    async def incr(self, key: str, ttl: int) -> int:
        n = await self._r.incr(key)
        if n == 1:
            await self._r.expire(key, ttl)
        return int(n)

    async def ping(self) -> bool:
        try:
            return bool(await self._r.ping())
        except Exception:
            return False


_cache: Cache | None = None


def get_cache() -> Cache:
    global _cache
    if _cache is None:
        url = get_settings().redis_url
        _cache = RedisCache(url) if url else MemoryCache()
    return _cache

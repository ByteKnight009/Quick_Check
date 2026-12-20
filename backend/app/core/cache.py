import json
import logging
import re
import time
from collections import OrderedDict
from typing import Any

import redis.asyncio as redis
from redis.exceptions import RedisError

from app.core.config import Settings, get_settings

logger = logging.getLogger(__name__)


def normalize_query(query: str) -> str:
    return re.sub(r"\s+", " ", query.strip().lower())


def build_search_key(platform: str, query: str, geo_bucket: str) -> str:
    return f"qc:search:{platform.lower()}:{geo_bucket}:{normalize_query(query)}"


class InMemoryTTLCache:
    """Bounded LRU in-memory TTL cache for local dev and Redis fallback."""

    def __init__(self, max_entries: int = 2000) -> None:
        self._max_entries = max_entries
        self._store: OrderedDict[str, tuple[float, str]] = OrderedDict()

    def get(self, key: str) -> str | None:
        entry = self._store.get(key)
        if entry is None:
            return None
        expires_at, raw = entry
        if time.monotonic() >= expires_at:
            self._store.pop(key, None)
            return None
        self._store.move_to_end(key)
        return raw

    def set(self, key: str, value: str, ttl_seconds: int) -> None:
        if ttl_seconds <= 0:
            return
        now = time.monotonic()
        if len(self._store) >= self._max_entries and key not in self._store:
            expired_keys = [k for k, (exp, _) in self._store.items() if now >= exp]
            for k in expired_keys:
                self._store.pop(k, None)
            while len(self._store) >= self._max_entries:
                self._store.popitem(last=False)
        self._store[key] = (now + ttl_seconds, value)
        self._store.move_to_end(key)

    def clear(self) -> None:
        self._store.clear()


class CacheService:
    """Uses Redis when REDIS_URL is configured; falls back gracefully to in-memory TTL cache."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self._memory = InMemoryTTLCache()
        self._redis: redis.Redis | None = None

    @property
    def backend_name(self) -> str:
        return "redis" if self.settings.redis_url else "memory"

    def _get_redis(self) -> redis.Redis | None:
        if not self.settings.redis_url:
            return None
        if self._redis is None:
            self._redis = redis.from_url(
                self.settings.redis_url,
                decode_responses=True,
                socket_connect_timeout=2.0,
                socket_timeout=2.0,
            )
        return self._redis

    async def get_json(self, key: str) -> Any | None:
        client = self._get_redis()
        if client is not None:
            try:
                raw = await client.get(key)
                if raw is None:
                    return None
                return json.loads(raw)
            except (RedisError, OSError, ValueError) as exc:
                logger.warning("Redis GET failed (%s); falling back to memory cache", type(exc).__name__)

        raw = self._memory.get(key)
        return json.loads(raw) if raw is not None else None

    async def set_json(self, key: str, value: Any, ttl_seconds: int | None = None) -> None:
        ttl = ttl_seconds if ttl_seconds is not None else self.settings.cache_ttl_seconds
        raw = json.dumps(value, default=str)

        client = self._get_redis()
        if client is not None:
            try:
                await client.set(key, raw, ex=ttl)
                return
            except (RedisError, OSError, TypeError, ValueError) as exc:
                logger.warning("Redis SET failed (%s); writing to memory cache", type(exc).__name__)

        self._memory.set(key, raw, ttl)

    async def close(self) -> None:
        if self._redis is not None:
            await self._redis.aclose()
            self._redis = None
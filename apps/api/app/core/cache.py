from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Any

import orjson
import redis.asyncio as aioredis

from app.core.config import get_settings


class _MemoryStore:
    """In-memory async TTL fallback used in unit tests or when Redis is unreachable."""

    def __init__(self) -> None:
        self._data: dict[str, tuple[str, float | None]] = {}

    def _purge_if_expired(self, key: str) -> None:
        item = self._data.get(key)
        if item is not None and item[1] is not None and item[1] <= time.monotonic():
            self._data.pop(key, None)

    async def ping(self) -> bool:
        return True

    async def get(self, key: str) -> str | None:
        self._purge_if_expired(key)
        item = self._data.get(key)
        return item[0] if item else None

    async def set(self, key: str, value: str, ex: int | None = None) -> bool:
        expire_at = (time.monotonic() + ex) if ex else None
        self._data[key] = (value, expire_at)
        return True

    async def delete(self, *keys: str) -> int:
        removed = 0
        for key in keys:
            if key in self._data:
                del self._data[key]
                removed += 1
        return removed

    async def incrby(self, key: str, amount: int = 1) -> int:
        self._purge_if_expired(key)
        cur = self._data.get(key)
        val = int(cur[0]) if cur else 0
        new_val = val + amount
        exp = cur[1] if cur else None
        self._data[key] = (str(new_val), exp)
        return new_val

    async def expire(self, key: str, seconds: int) -> bool:
        self._purge_if_expired(key)
        if key in self._data:
            self._data[key] = (self._data[key][0], time.monotonic() + seconds)
            return True
        return False

    async def delete_prefix(self, prefix: str) -> int:
        keys = [k for k in list(self._data.keys()) if k.startswith(prefix)]
        for k in keys:
            del self._data[k]
        return len(keys)

    async def close(self) -> None:
        self._data.clear()


class CacheService:
    def __init__(self) -> None:
        self._redis: aioredis.Redis | None = None
        self._memory = _MemoryStore()
        self._use_memory = False

    async def connect(self, force_memory: bool = False) -> None:
        if force_memory:
            self._use_memory = True
            self._redis = None
            return
        settings = get_settings()
        if not settings.REDIS_URL or settings.REDIS_URL.startswith("memory://"):
            self._use_memory = True
            self._redis = None
            return
        try:
            client = aioredis.from_url(
                settings.REDIS_URL,
                encoding="utf-8",
                decode_responses=True,
                socket_connect_timeout=2,
                socket_timeout=2,
            )
            await client.ping()
            self._redis = client
            self._use_memory = False
        except Exception:
            self._redis = None
            self._use_memory = True

    async def close(self) -> None:
        if self._redis is not None:
            await self._redis.aclose()
            self._redis = None
        await self._memory.close()

    async def health(self) -> str:
        if self._redis is not None:
            try:
                await self._redis.ping()
                return "ok"
            except Exception:
                return "degraded"
        return "memory"

    async def get_raw(self, key: str) -> str | None:
        if self._redis is not None:
            try:
                return await self._redis.get(key)
            except Exception:
                pass
        return await self._memory.get(key)

    async def set_raw(self, key: str, value: str, ttl: int | None = None) -> None:
        if self._redis is not None:
            try:
                await self._redis.set(key, value, ex=ttl)
                return
            except Exception:
                pass
        await self._memory.set(key, value, ex=ttl)

    async def delete(self, *keys: str) -> None:
        if not keys:
            return
        if self._redis is not None:
            try:
                await self._redis.delete(*keys)
                return
            except Exception:
                pass
        await self._memory.delete(*keys)

    async def delete_prefix(self, prefix: str) -> None:
        if self._redis is not None:
            try:
                cursor = 0
                pattern = f"{prefix}*"
                while True:
                    cursor, keys = await self._redis.scan(cursor=cursor, match=pattern, count=100)
                    if keys:
                        await self._redis.delete(*keys)
                    if cursor == 0:
                        break
                return
            except Exception:
                pass
        await self._memory.delete_prefix(prefix)

    async def get_json(self, key: str) -> Any | None:
        raw = await self.get_raw(key)
        if raw is None:
            return None
        try:
            return orjson.loads(raw)
        except Exception:
            return None

    async def set_json(self, key: str, value: Any, ttl: int = 300) -> None:
        raw = orjson.dumps(value).decode("utf-8")
        await self.set_raw(key, raw, ttl=ttl)

    # --- Exam Lock Helpers ---
    def _exam_lock_key(self, user_id: str) -> str:
        return f"exam_lock:{user_id}"

    async def set_exam_lock(
        self, user_id: str, exam_id: str, attempt_id: str, ttl_seconds: int
    ) -> None:
        payload = {"exam_id": exam_id, "attempt_id": attempt_id}
        await self.set_json(self._exam_lock_key(user_id), payload, ttl=max(60, ttl_seconds))

    async def get_exam_lock(self, user_id: str) -> dict[str, str] | None:
        data = await self.get_json(self._exam_lock_key(user_id))
        return data if isinstance(data, dict) else None

    async def clear_exam_lock(self, user_id: str) -> None:
        await self.delete(self._exam_lock_key(user_id))

    # --- Per-Student Daily AI Token Quota Helpers ---
    def _quota_key(self, user_id: str) -> str:
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        return f"ai_quota:{user_id}:{today}"

    async def get_daily_tokens_used(self, user_id: str) -> int:
        raw = await self.get_raw(self._quota_key(user_id))
        try:
            return int(raw) if raw is not None else 0
        except ValueError:
            return 0

    async def incr_daily_tokens(self, user_id: str, tokens: int) -> int:
        key = self._quota_key(user_id)
        if self._redis is not None:
            try:
                pipe = self._redis.pipeline()
                pipe.incrby(key, max(0, tokens))
                pipe.expire(key, 90000)
                res = await pipe.execute()
                return int(res[0])
            except Exception:
                pass
        val = await self._memory.incrby(key, max(0, tokens))
        await self._memory.expire(key, 90000)
        return val


cache = CacheService()

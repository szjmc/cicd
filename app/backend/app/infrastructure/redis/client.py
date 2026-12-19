"""带优雅内存兜底的 Redis 适配器（绝不作为唯一业务存储）。"""
import json
import threading
import time
from typing import Any, Optional

from app.core.config import get_settings


class InMemoryRedis:
    def __init__(self):
        self._store: dict[str, tuple[Any, Optional[float]]] = {}
        self._lock = threading.Lock()

    def _expired(self, key: str) -> bool:
        item = self._store.get(key)
        if not item:
            return True
        _, exp = item
        if exp is not None and exp < time.time():
            self._store.pop(key, None)
            return True
        return False

    def get(self, key: str) -> Optional[str]:
        with self._lock:
            if self._expired(key):
                return None
            return self._store[key][0]

    def set(self, key: str, value: str, ex: int | None = None) -> bool:
        with self._lock:
            self._store[key] = (value, time.time() + ex if ex else None)
            return True

    def delete(self, key: str) -> int:
        with self._lock:
            return 1 if self._store.pop(key, None) else 0

    def incr(self, key: str) -> int:
        with self._lock:
            cur = int(self.get(key) or 0) + 1
            self.set(key, str(cur))
            return cur

    def ping(self) -> bool:
        return True


_client = None


def get_redis():
    global _client
    if _client is not None:
        return _client
    settings = get_settings()
    try:
        import redis as redis_lib
        c = redis_lib.from_url(settings.REDIS_URL, socket_connect_timeout=0.3, decode_responses=True)
        c.ping()
        _client = c
    except Exception:
        _client = InMemoryRedis()
    return _client


def cache_get_json(key: str):
    raw = get_redis().get(key)
    if not raw:
        return None
    try:
        return json.loads(raw)
    except Exception:
        return None


def cache_set_json(key: str, value: Any, ttl: int = 300):
    get_redis().set(key, json.dumps(value, default=str), ex=ttl)

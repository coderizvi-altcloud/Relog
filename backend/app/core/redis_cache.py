"""Refresh-token store backed by Redis, with an in-memory fallback.

When ``REDIS_URL`` is set the store uses that Redis instance (e.g. Upstash /
local redis-server). Otherwise it transparently falls back to a process-local
dict so the app runs and tests pass without a Redis server.
"""

from __future__ import annotations

import logging
import secrets
import threading
import time

from .config import settings

logger = logging.getLogger("relog.redis")

_REFRESH_TTL_SECONDS = settings.refresh_token_expire_days * 24 * 60 * 60


def _try_connect(redis_url: str | None):
    """Return a Redis client when ``redis_url`` is reachable, else ``None``.

    Any problem (bad URL, TLS missing, instance paused, firewall) falls back
    to the in-memory store instead of blocking startup — with a short timeout
    so an unreachable host costs milliseconds, not minutes.
    """
    if not redis_url:
        return None
    try:
        import redis

        client = redis.from_url(
            redis_url,
            decode_responses=True,
            socket_connect_timeout=3,
            socket_timeout=3,
        )
        client.ping()
        return client
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "REDIS_URL unreachable (%s) — falling back to the in-process store.",
            exc,
        )
        return None


class _MemoryStore:
    """Thread-safe in-memory store mimicking the Redis interface we use."""

    def __init__(self) -> None:
        self._data: dict[str, tuple[str, float]] = {}
        self._lock = threading.Lock()

    def set(self, token: str, value: str, ex: int) -> None:
        with self._lock:
            self._data[token] = (value, time.monotonic() + ex)

    def get(self, token: str) -> str | None:
        with self._lock:
            entry = self._data.get(token)
            if entry is None:
                return None
            value, expires_at = entry
            if time.monotonic() > expires_at:
                self._data.pop(token, None)
                return None
            return value

    def delete(self, token: str) -> None:
        with self._lock:
            self._data.pop(token, None)


class RefreshTokenStore:
    """Store/validate/revoke refresh tokens for a user.

    Each refresh token maps to a user id and expires after
    ``REFRESH_TOKEN_EXPIRE_DAYS``.
    """

    def __init__(self, redis_url: str | None = settings.redis_url) -> None:
        self._redis_url = redis_url
        self._redis = _try_connect(redis_url)
        self._memory = _MemoryStore() if self._redis is None else None

    @property
    def available(self) -> bool:
        return self._redis is not None

    def issue(self, user_id: str) -> str:
        """Create a new refresh token bound to ``user_id``."""
        token = secrets.token_urlsafe(48)
        self.set(token, user_id, _REFRESH_TTL_SECONDS)
        return token

    def set(self, token: str, user_id: str, ttl_seconds: int) -> None:
        if self._redis is not None:
            self._redis.set(token, user_id, ex=ttl_seconds)
        else:
            self._memory.set(token, user_id, ttl_seconds)

    def user_id(self, token: str) -> str | None:
        if self._redis is not None:
            return self._redis.get(token)
        return self._memory.get(token)

    def revoke(self, token: str) -> None:
        if self._redis is not None:
            self._redis.delete(token)
        else:
            self._memory.delete(token)


class LoginThrottle:
    """Per-account brute-force protection (Redis-backed, in-memory fallback).

    Complements slowapi's per-IP limit: after ``MAX_ATTEMPTS`` failed password
    attempts for one email, that account is locked out for ``LOCKOUT_SECONDS``.
    A successful login resets the counter for the account.
    """

    MAX_ATTEMPTS = 10
    WINDOW_SECONDS = 900
    LOCKOUT_SECONDS = 900

    def __init__(self, redis_url: str | None = settings.redis_url) -> None:
        self._redis_url = redis_url
        self._redis = _try_connect(redis_url)
        self._memory: dict[str, str] = {} if self._redis is None else None

    @staticmethod
    def _key(email: str) -> str:
        return f"login:throttle:{email.lower()}"

    def _read(self, email: str) -> tuple[int, float]:
        """Return ``(fail_count, locked_until_monotonic)`` for an email."""
        raw = None
        if self._redis is not None:
            raw = self._redis.get(self._key(email))
        elif self._memory is not None:
            raw = self._memory.get(self._key(email))
        if not raw:
            return 0, 0.0
        try:
            count, locked_until = raw.split(",", 1)
            return int(count), float(locked_until)
        except (TypeError, ValueError):
            return 0, 0.0

    def _write(self, email: str, count: int, locked_until: float) -> None:
        raw = f"{count},{locked_until}"
        ttl = self.WINDOW_SECONDS + self.LOCKOUT_SECONDS
        if self._redis is not None:
            self._redis.setex(self._key(email), ttl, raw)
        elif self._memory is not None:
            self._memory[self._key(email)] = raw

    def locked_out(self, email: str) -> bool:
        _, locked_until = self._read(email)
        return time.monotonic() < locked_until

    def record_failure(self, email: str) -> None:
        now = time.monotonic()
        count, locked_until = self._read(email)
        if locked_until > now:
            return
        count += 1
        if count >= self.MAX_ATTEMPTS:
            count = 0
            locked_until = now + self.LOCKOUT_SECONDS
        self._write(email, count, locked_until)

    def reset(self, email: str) -> None:
        key = self._key(email)
        if self._redis is not None:
            self._redis.delete(key)
        elif self._memory is not None:
            self._memory.pop(key, None)


# Singleton shared across the app.
refresh_token_store: RefreshTokenStore = RefreshTokenStore()
login_throttle: LoginThrottle = LoginThrottle()

"""Async Redis engine.

Thin wrapper around ``redis.asyncio`` providing a single shared client plus
a helper to initialise an async stored-rate-limit / cache backend. When no
``REDIS_URL`` is configured the client is ``None`` and callers should fall
back to in-process implementations (see ``core/redis_cache`` and
``core/rate_limit``).
"""

from __future__ import annotations

from .config import settings


def build_redis_engine(url: str | None = None):
    """Return a lazily-connecting async Redis client, or ``None``.

    The client uses ``decode_responses=True`` so values come back as ``str``.
    """
    url = url or settings.redis_url
    if not url:
        return None

    from redis.asyncio import from_url

    return from_url(url, decode_responses=True)


# Singleton async Redis engine shared across the app. ``None`` when Redis is
# not configured (the app then uses in-memory fallbacks transparently).
redis_engine = build_redis_engine()

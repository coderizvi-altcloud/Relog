"""Security primitives: password hashing, JWT tokens, API key helpers.

Follows current practice for a FastAPI app:
* Passwords are hashed with bcrypt and never stored in plaintext.
* Access tokens are short-lived JWTs signed with HS256.
* Refresh tokens are opaque random strings stored server-side (see
  ``core.redis_cache``) so they can be revoked/wheel-rotated.
"""

from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any

import bcrypt
import jwt

from .config import settings

_BCRYPT_MAX_BYTES = 72


def _password_bytes(password: str) -> bytes:
    encoded = password.encode("utf-8")
    if len(encoded) > _BCRYPT_MAX_BYTES:
        raise ValueError(f"password cannot be longer than {_BCRYPT_MAX_BYTES} bytes")
    return encoded


# --- Password hashing ------------------------------------------------------


def hash_password(password: str) -> str:
    """Return a salted bcrypt hash suitable for storage."""
    return bcrypt.hashpw(_password_bytes(password), bcrypt.gensalt()).decode("utf-8")


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Return ``True`` if ``plain_password`` matches ``hashed_password``."""
    try:
        return bcrypt.checkpw(
            _password_bytes(plain_password),
            hashed_password.encode("utf-8"),
        )
    except ValueError:
        return False


# --- JWT access tokens -----------------------------------------------------


def create_access_token(subject: str, expires_delta: timedelta | None = None) -> str:
    """Create a short-lived JWT whose ``sub`` is the user id."""
    expire = datetime.now(timezone.utc) + (
        expires_delta or timedelta(minutes=settings.access_token_expire_minutes)
    )
    payload = {"sub": subject, "exp": expire, "iat": datetime.now(timezone.utc), "typ": "access"}
    return jwt.encode(payload, settings.secret_key, algorithm=settings.algorithm)


def create_refresh_token(subject: str, expires_delta: timedelta | None = None) -> str:
    """Create a JWT-labelled refresh token (opaque store is preferred though).

    ``core.redis_cache`` issues its own random refresh tokens; this helper is
    provided for setups that want a symmetric JWT refresh token instead.
    """
    expire = datetime.now(timezone.utc) + (
        expires_delta or timedelta(days=settings.refresh_token_expire_days)
    )
    payload = {"sub": subject, "exp": expire, "iat": datetime.now(timezone.utc), "typ": "refresh"}
    return jwt.encode(payload, settings.secret_key, algorithm=settings.algorithm)


def decode_token(token: str) -> dict[str, Any]:
    """Decode and validate a JWT, raising on invalid/expired signatures."""
    return jwt.decode(token, settings.secret_key, algorithms=[settings.algorithm])


def decode_access_token(token: str) -> dict[str, Any]:
    """Decode an access token (rejecting refresh tokens by type)."""
    payload = decode_token(token)
    if payload.get("typ") not in (None, "access"):
        raise jwt.InvalidTokenError("Not an access token")
    return payload


# --- API keys (used by the shipping agent) ---------------------------------


def hash_api_key(key: str) -> str:
    """Deterministic digest used to store/lookup API keys (never store raw)."""
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def generate_api_key() -> tuple[str, str, str]:
    """Return ``(raw_key, prefix, key_hash)``.

    The raw key is shown to the user exactly once; only the hash is stored.
    """
    raw = "relog_" + secrets.token_urlsafe(24)
    return raw, raw[:14], hash_api_key(raw)

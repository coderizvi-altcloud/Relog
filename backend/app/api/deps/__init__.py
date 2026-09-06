"""Shared FastAPI dependencies."""

from __future__ import annotations

from fastapi import Depends, HTTPException, Header, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from ...core.database import SessionLocal, get_async_db
from ...core.rate_limit import limiter
from ...core.security import decode_access_token
from ...crud.api_key import find_user_id_by_key
from ...crud.user import get_by_id
from ...models.user import User

_bearer = HTTPBearer(auto_error=False)


@limiter.limit("600/minute")
def rate_limit_stream(request: Request) -> None:
    """Count every ``/logs/stream`` request (runs before auth resolves).

    Generous on purpose: a continuous agent tails logs in small batches, so a
    tight per-IP limit would throttle legitimate shipping. The per-user auth
    boundary and per-account intent checks still apply downstream.
    """


def _resolve_user_id(
    *, api_key: str | None, credentials: HTTPAuthorizationCredentials | None
) -> str | None:
    """Resolve a user id from an API key header, a ``relog_`` bearer token, or a JWT."""
    token = api_key or (credentials.credentials if credentials else None)
    if not token:
        return None

    if token.startswith("relog_"):
        db = SessionLocal()
        try:
            return find_user_id_by_key(db, token)
        finally:
            db.close()

    # Otherwise treat it as a JWT bearer token.
    try:
        payload = decode_access_token(token)
    except Exception:
        return None
    subject = payload.get("sub")
    return subject if isinstance(subject, str) else None


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
) -> str:
    """Return the user id from a bearer token (JWT or API key), or 401."""
    user_id = _resolve_user_id(api_key=None, credentials=credentials)
    if user_id is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
        )
    return user_id


def get_current_user_id(
    api_key: str | None = Header(default=None, alias="X-API-Key"),
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
) -> str:
    """Resolve the user id from an API key OR a bearer token, or 401.

    Agents use ``X-API-Key`` (or ``Bearer relog_...``); interactive clients
    use OAuth JWTs.
    """
    user_id = _resolve_user_id(api_key=api_key, credentials=credentials)
    if user_id is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Provide an X-API-Key header or a bearer token",
        )
    return user_id


def get_current_user_id_optional(
    api_key: str | None = Header(default=None, alias="X-API-Key"),
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
) -> str | None:
    """Like :func:`get_current_user_id` but returns ``None`` when unauthenticated.

    Lets a caller upload with only their own Groq key (no Relog credentials);
    the endpoint holds the decision about whether that is acceptable.
    """
    return _resolve_user_id(api_key=api_key, credentials=credentials)


async def get_current_user_async(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    db: AsyncSession = Depends(get_async_db),
) -> User:
    """Return the authenticated ``User`` row (async path).

    Uses the blessed ``get_async_db`` generator dependency (context-managed),
    so the DB session is always closed instead of leaking a per-request
    ``AsyncSessionLocal()`` connection.
    """
    user_id = _resolve_user_id(api_key=None, credentials=credentials)
    if user_id is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
        )
    user = await get_by_id(db, user_id)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found",
        )
    return user
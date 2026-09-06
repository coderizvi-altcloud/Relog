from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from ....api.deps import get_current_user_async
from ....core.config import settings
from ....core.database import get_async_db, get_db
from ....core.rate_limit import limiter
from ....core.redis_cache import login_throttle, refresh_token_store
from ....core.security import create_access_token
from ....crud import user as user_crud
from ....models.user import User
from ....schemas.user import (
    AuthTokensOut,
    OAuthTokenIn,
    RefreshTokenIn,
    TokenOut,
    UserCreate,
    UserLogin,
    UserOut,
)
from ....services import oauth

router = APIRouter(prefix="/auth", tags=["auth"])


class PublicConfig(BaseModel):
    """Non-secret settings the web UI renders against (login buttons, etc.)."""

    google_client_id: str | None
    google_configured: bool
    github_configured: bool
    groq_configured: bool


@router.get("/config", response_model=PublicConfig)
def public_config():
    """Non-secret values the web UI needs to render (Google client id, etc.)."""
    return PublicConfig(
        google_client_id=settings.google_client_id,
        google_configured=bool(settings.google_client_id),
        github_configured=True,  # this token flow needs no server-side secret
        groq_configured=bool(settings.groq_key),
    )


@router.get("/me", response_model=UserOut)
async def me(user: User = Depends(get_current_user_async)):
    """Return the authenticated user (name, avatar, provider) for the UI header."""
    return user


def _issue_tokens(user_id: str) -> AuthTokensOut:
    """Return a fresh access token plus a Redis-backed refresh token."""
    return AuthTokensOut(
        access_token=create_access_token(subject=user_id),
        refresh_token=refresh_token_store.issue(user_id),
    )


@router.post("/register", response_model=TokenOut, status_code=201)
@limiter.limit("10/minute")
async def register(
    request: Request,
    body: UserCreate,
    db: AsyncSession = Depends(get_async_db),
):
    """Create a local account and return access + refresh tokens."""
    existing = await user_crud.get_by_email(db, body.email)
    if existing is not None:
        # Deliberately generic: distinguishing "already registered" from other
        # failures would let anyone enumerate which emails have accounts here.
        raise HTTPException(
            status_code=409,
            detail="Could not create an account with this email",
        )
    user = await user_crud.create_user(
        db,
        email=body.email,
        password=body.password,
        name=body.name,
        provider="local",
    )
    tokens = _issue_tokens(user.id)
    return TokenOut(
        access_token=tokens.access_token,
        refresh_token=tokens.refresh_token,
        user=UserOut.model_validate(user),
    )


@router.post("/login", response_model=TokenOut)
@limiter.limit("10/minute")
async def login(
    request: Request,
    body: UserLogin,
    db: AsyncSession = Depends(get_async_db),
):
    """Authenticate with email + password and return access + refresh tokens.

    In addition to the per-IP rate limit, failed attempts for a given email are
    tracked so an account is temporarily locked out after repeated failures
    (per-account credential-stuffing protection).
    """
    email = body.email.lower()
    if login_throttle.locked_out(email):
        # 423 (Locked) is used instead of 429 so the account lockout is
        # distinguishable from slowapi's per-IP rate limit; the generic 429
        # handler would otherwise mask the reason.
        raise HTTPException(
            status_code=423,
            detail="Too many failed attempts. Try again later.",
        )

    user = await user_crud.authenticate(db, email, body.password)
    if user is None:
        login_throttle.record_failure(email)
        raise HTTPException(
            status_code=401,
            detail="Incorrect email or password",
        )
    login_throttle.reset(email)
    await user_crud.touch_last_login(db, user)
    tokens = _issue_tokens(user.id)
    return TokenOut(
        access_token=tokens.access_token,
        refresh_token=tokens.refresh_token,
        user=UserOut.model_validate(user),
    )


def _oauth_token(body: OAuthTokenIn | None, query_token: str | None) -> str:
    """Resolve the client-supplied OAuth token from JSON body or query param.

    Both spellings are accepted so any frontend (or a bare OAuth redirect with
    just a query string) can log in: ``POST /auth/google {"access_token": ...}``
    or ``POST /auth/google?access_token=...``.
    """
    token = query_token or (body.access_token if body else None)
    if not token:
        raise HTTPException(status_code=422, detail="Missing access_token")
    return token


@router.post("/google", response_model=TokenOut)
@limiter.limit("10/minute")
def login_google(
    request: Request,
    body: OAuthTokenIn | None = Body(default=None),
    access_token: str | None = Query(default=None),
    db: Session = Depends(get_db),
):
    user = oauth.authenticate_google(db, _oauth_token(body, access_token))
    tokens = _issue_tokens(user.id)
    return TokenOut(
        access_token=tokens.access_token,
        refresh_token=tokens.refresh_token,
        user=UserOut.model_validate(user),
    )


@router.post("/github", response_model=TokenOut)
@limiter.limit("10/minute")
def login_github(
    request: Request,
    body: OAuthTokenIn | None = Body(default=None),
    access_token: str | None = Query(default=None),
    db: Session = Depends(get_db),
):
    user = oauth.authenticate_github(db, _oauth_token(body, access_token))
    tokens = _issue_tokens(user.id)
    return TokenOut(
        access_token=tokens.access_token,
        refresh_token=tokens.refresh_token,
        user=UserOut.model_validate(user),
    )


@router.post("/refresh", response_model=AuthTokensOut)
@limiter.limit("30/minute")
def refresh_tokens(request: Request, body: RefreshTokenIn):
    """Exchange a refresh token for a fresh access + refresh token pair."""
    user_id = refresh_token_store.user_id(body.refresh_token)
    if user_id is None:
        raise HTTPException(status_code=401, detail="Invalid or expired refresh token")
    # Rotate: invalidate the old refresh token and issue a new one.
    refresh_token_store.revoke(body.refresh_token)
    return _issue_tokens(user_id)


@router.post("/logout", status_code=204)
@limiter.limit("30/minute")
def logout(request: Request, body: RefreshTokenIn):
    """Revoke the refresh token so the session cannot be extended further."""
    refresh_token_store.revoke(body.refresh_token)
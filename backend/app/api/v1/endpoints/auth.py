from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from ....core.config import settings
from ....core.database import get_async_db, get_db
from ....core.rate_limit import limiter
from ....core.redis_cache import refresh_token_store
from ....core.security import create_access_token
from ....crud import user as user_crud
from ....schemas.user import (
    AuthTokensOut,
    RefreshTokenIn,
    TokenOut,
    UserCreate,
    UserLogin,
    UserOut,
)
from ....services import oauth

router = APIRouter(prefix="/auth", tags=["auth"])


class PublicConfig(BaseModel):
    google_client_id: str | None
    groq_configured: bool


@router.get("/config", response_model=PublicConfig)
def public_config():
    """Non-secret values the web UI needs to render (Google client id, etc.)."""
    return PublicConfig(
        google_client_id=config.settings.google_client_id,
        groq_configured=bool(config.settings.groq_key),
    )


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
        raise HTTPException(
            status_code=409,
            detail="An account with this email already exists",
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
    """Authenticate with email + password and return access + refresh tokens."""
    user = await user_crud.authenticate(db, body.email, body.password)
    if user is None:
        raise HTTPException(
            status_code=401,
            detail="Incorrect email or password",
        )
    await user_crud.touch_last_login(db, user)
    tokens = _issue_tokens(user.id)
    return TokenOut(
        access_token=tokens.access_token,
        refresh_token=tokens.refresh_token,
        user=UserOut.model_validate(user),
    )


@router.post("/google", response_model=TokenOut)
@limiter.limit("10/minute")
def login_google(request: Request, access_token: str, db: Session = Depends(get_db)):
    user = oauth.authenticate_google(db, access_token)
    tokens = _issue_tokens(user.id)
    return TokenOut(
        access_token=tokens.access_token,
        refresh_token=tokens.refresh_token,
        user=UserOut.model_validate(user),
    )


@router.post("/github", response_model=TokenOut)
@limiter.limit("10/minute")
def login_github(request: Request, access_token: str, db: Session = Depends(get_db)):
    user = oauth.authenticate_github(db, access_token)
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
"""Async CRUD for users (local email/password registration & OAuth)."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from ..core.security import hash_password, verify_password
from ..models.user import User

_PASSWORD_ATTR = "hashed_password"


def new_id() -> str:
    return uuid.uuid4().hex


async def get_by_email(db: AsyncSession, email: str) -> User | None:
    result = await db.execute(select(User).where(User.email == email.lower()))
    return result.scalar_one_or_none()


async def get_by_id(db: AsyncSession, user_id: str) -> User | None:
    return await db.get(User, user_id)


async def create_user(
    db: AsyncSession,
    *,
    email: str,
    password: str | None = None,
    name: str | None = None,
    provider: str = "local",
    provider_user_id: str | None = None,
    avatar_url: str | None = None,
) -> User:
    """Create a user, hashing the password when supplied (local accounts)."""
    user = User(
        id=new_id(),
        email=email.lower(),
        name=name,
        avatar_url=avatar_url,
        provider=provider,
        provider_user_id=provider_user_id,
        hashed_password=hash_password(password) if password else None,
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)
    return user


def create_user_sync(
    db: Session,
    *,
    email: str,
    password: str | None = None,
    name: str | None = None,
    provider: str = "local",
    provider_user_id: str | None = None,
    avatar_url: str | None = None,
) -> User:
    """Synchronous variant used by the OAuth (Google/GitHub) flow."""
    user = User(
        id=new_id(),
        email=email.lower() if email else None,
        name=name,
        avatar_url=avatar_url,
        provider=provider,
        provider_user_id=provider_user_id,
        hashed_password=hash_password(password) if password else None,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


async def authenticate(db: AsyncSession, email: str, password: str) -> User | None:
    """Return the user if ``email``/``password`` match, else ``None``."""
    user = await get_by_email(db, email)
    if user is None or not user.hashed_password:
        return None
    if not verify_password(password, user.hashed_password):
        return None
    return user


async def touch_last_login(db: AsyncSession, user: User) -> None:
    user.last_login_at = datetime.now(timezone.utc)
    await db.commit()

"""CRUD for API keys."""

from __future__ import annotations

import secrets

from sqlalchemy.orm import Session

from ..core.security import generate_api_key, hash_api_key
from ..models.api_key import ApiKey


def create_api_key(db: Session, user_id: str, name: str | None = None) -> tuple[ApiKey, str]:
    """Persist a new key; returns ``(row, raw_key)`` — raw key shown once."""
    raw, prefix, key_hash = generate_api_key()
    row = ApiKey(user_id=user_id, key_hash=key_hash, prefix=prefix, name=name)
    db.add(row)
    db.commit()
    db.refresh(row)
    return row, raw


def list_api_keys(db: Session, user_id: str) -> list[ApiKey]:
    return (
        db.query(ApiKey)
        .filter(ApiKey.user_id == user_id, ApiKey.revoked_at.is_(None))
        .order_by(ApiKey.created_at.desc())
        .all()
    )


def revoke_api_key(db: Session, user_id: str, key_id: int) -> ApiKey | None:
    row = (
        db.query(ApiKey)
        .filter(ApiKey.id == key_id, ApiKey.user_id == user_id)
        .first()
    )
    if row and row.revoked_at is None:
        from datetime import datetime

        row.revoked_at = datetime.utcnow()
        db.commit()
    return row


def find_user_id_by_key(db: Session, api_key: str) -> str | None:
    """Return the user id owning ``api_key``, or ``None`` if invalid/revoked."""
    key_hash = hash_api_key(api_key)
    row = (
        db.query(ApiKey)
        .filter(ApiKey.key_hash == key_hash, ApiKey.revoked_at.is_(None))
        .first()
    )
    return row.user_id if row else None
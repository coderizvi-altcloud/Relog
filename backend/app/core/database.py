"""Database engines and session factories.

Provides **both** an async engine/session (the primary, production path) and a
synchronous engine/session for code paths that still run blocking (the log
ingester / agent worker threads, and OAuth helpers).
"""

from __future__ import annotations

from .config import settings

# Primary async engine + session (Postgres via asyncpg, or async SQLite).
if settings.database_url.startswith("sqlite"):
    from sqlalchemy.ext.asyncio import (
        AsyncSession,
        async_sessionmaker,
        create_async_engine,
    )

    async_engine = create_async_engine(
        settings.database_url,
        connect_args={"check_same_thread": False},
    )
else:
    from sqlalchemy.ext.asyncio import (
        AsyncSession,
        async_sessionmaker,
        create_async_engine,
    )

    async_engine = create_async_engine(
        settings.database_url,
        pool_pre_ping=True,
        pool_recycle=300,
    )

AsyncSessionLocal = async_sessionmaker(
    async_engine, class_=AsyncSession, expire_on_commit=False, autoflush=False
)

# Synchronous engine + session (used by blocking/threaded paths).
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import declarative_base, sessionmaker  # noqa: E402

_sync_url = settings.database_url.replace("+aiosqlite", "").replace("+asyncpg", "")
if _sync_url.startswith("sqlite"):
    engine = create_engine(_sync_url, connect_args={"check_same_thread": False})
else:
    engine = create_engine(_sync_url, pool_pre_ping=True, pool_recycle=300)

SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False)
Base = declarative_base()


def get_db():
    """Synchronous dependency used by blocking endpoints / workers."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


async def get_async_db():
    """Asynchronous dependency (primary path)."""
    async with AsyncSessionLocal() as session:
        yield session

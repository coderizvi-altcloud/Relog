"""Database engines and session factories.

Provides **both** an async engine/session (the primary, production path) and a
synchronous engine/session for code paths that still run blocking (the log
ingester / agent worker threads, and OAuth helpers).
"""

from __future__ import annotations

from .config import settings


def _engine_url(url: str) -> str:
    """Normalize a connection string for the engines below.

    Providers (Neon, etc.) hand out plain ``postgresql://`` URLs, which SQLAlchemy
    maps to the legacy psycopg2 driver. The project's single Postgres dependency
    is psycopg 3, so route plain Postgres URLs through ``postgresql+psycopg`` —
    one package serves both the async and the sync engine.
    """
    if url.startswith("postgresql://"):
        return url.replace("postgresql://", "postgresql+psycopg://", 1)
    return url


_db_url = _engine_url(settings.database_url)

# Primary async engine + session (Postgres via psycopg, or async SQLite).
if _db_url.startswith("sqlite"):
    from sqlalchemy.ext.asyncio import (
        AsyncSession,
        async_sessionmaker,
        create_async_engine,
    )

    async_engine = create_async_engine(
        _db_url,
        connect_args={"check_same_thread": False},
    )
else:
    from sqlalchemy.ext.asyncio import (
        AsyncSession,
        async_sessionmaker,
        create_async_engine,
    )

    async_engine = create_async_engine(
        _db_url,
        pool_pre_ping=True,
        pool_recycle=300,
    )

AsyncSessionLocal = async_sessionmaker(
    async_engine, class_=AsyncSession, expire_on_commit=False, autoflush=False
)

# Synchronous engine + session (used by blocking/threaded paths).
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import declarative_base, sessionmaker  # noqa: E402

_sync_url = _db_url.replace("+aiosqlite", "")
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

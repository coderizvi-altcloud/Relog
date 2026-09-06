"""Alembic environment, wired to the app's own settings/database URL.

``sqlalchemy.url`` is intentionally left blank in ``alembic.ini`` — every mode
(offline, online, autogenerate) takes ``settings.database_url`` so migrations
always target the same database the app runs on (Postgres in prod via the
``database.py`` URL normalization, SQLite locally/in tests).
"""

from __future__ import annotations

import sys
from logging.config import fileConfig
from pathlib import Path

from sqlalchemy import create_engine, pool

from alembic import context

_BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app import models  # noqa: F401  (register all tables on Base.metadata)
from app.core.config import settings
from app.core.database import Base

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def _db_url() -> str:
    """The app's connection string, normalized like ``database.py``.

    Providers hand out plain ``postgresql://`` URLs which SQLAlchemy maps to
    psycopg2; the project uses psycopg 3, so route those through
    ``postgresql+psycopg``. SQLite URLs drop the async driver suffix for the
    synchronous Alembic engine.
    """
    url = settings.database_url
    if url.startswith("postgresql://"):
        url = url.replace("postgresql://", "postgresql+psycopg://", 1)
    if url.startswith("sqlite") and "+aiosqlite" in url:
        url = url.replace("+aiosqlite", "")
    return url


def _connect_args(url: str) -> dict:
    if url.startswith("sqlite"):
        return {"check_same_thread": False}
    return {}


def run_migrations_offline() -> None:
    context.configure(
        url=_db_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = create_engine(
        _db_url(),
        poolclass=pool.NullPool,
        connect_args=_connect_args(_db_url()),
    )
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
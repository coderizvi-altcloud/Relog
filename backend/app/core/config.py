"""Application configuration loaded from the backend ``.env`` file.

Uses ``pydantic-settings`` so every value is typed, validated and reads from
environment variables / the ``.env`` file. Access a single shared instance via
``from ..core.config import settings``.
"""

from __future__ import annotations

from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_BACKEND_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    """Typed application settings (loaded from env vars / ``.env``)."""

    model_config = SettingsConfigDict(
        env_file=str(_BACKEND_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # --- AI / Groq ---------------------------------------------------------
    groq_api_key: str | None = None
    grok_api_key: str | None = None
    groq_model: str = "llama-3.3-70b-versatile"

    @field_validator("groq_api_key", mode="before")
    @classmethod
    def _groq_via_grok(cls, value: str | None, info) -> str | None:
        # Allow the older GROK_API_KEY spelling too.
        return value or info.data.get("grok_api_key")

    # --- Security / JWT ----------------------------------------------------
    secret_key: str = "change-me-in-production"
    algorithm: str = "HS256"
    access_token_expire_minutes: int = 15
    refresh_token_expire_days: int = 30
    password_min_length: int = 8

    # --- Database ----------------------------------------------------------
    # Set DATABASE_URL to a Postgres URL (postgresql+asyncpg://... or the
    # sqlalchemy connection string) to use Postgres, otherwise local SQLite
    # (async via aiosqlite).
    database_url: str = "sqlite+aiosqlite:///./relog.db"

    # --- Redis -------------------------------------------------------------
    # Used for the refresh-token store / rate limiting. Leave unset to fall
    # back to in-memory implementations.
    redis_url: str | None = None

    # --- CORS --------------------------------------------------------------
    cors_origins: list[str] = ["http://localhost:5173", "http://localhost:3000"]

    # --- OAuth (Google Identity Services, client-side) ---------------------
    google_client_id: str | None = None

    # Shorthand used across the codebase.
    @property
    def groq_key(self) -> str | None:
        return self.groq_api_key or self.grok_api_key


settings = Settings()

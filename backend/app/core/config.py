"""Application configuration loaded from the backend ``.env`` file.

Uses ``pydantic-settings`` so every value is typed, validated and reads from
environment variables / the ``.env`` file. Access a single shared instance via
``from ..core.config import settings``.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

_BACKEND_DIR = Path(__file__).resolve().parents[2]
_INSECURE_DEFAULT_SECRET = "change-me-in-production"


def _decode_str_list(value) -> list[str]:
    """Accept a list, a JSON array, or a friendly comma-separated string.

    pydantic-settings would otherwise require JSON for list fields in ``.env``;
    ``NoDecode`` lets the raw string through and this handles both spellings:
    ``CORS_ORIGINS=a,b`` or ``CORS_ORIGINS=["a","b"]``.
    """
    if isinstance(value, list):
        return [str(item) for item in value]
    if value is None:
        return []
    if not isinstance(value, str):
        return value
    text = value.strip()
    if not text:
        return []
    if text.startswith("["):
        return json.loads(text)
    return [part.strip() for part in text.split(",") if part.strip()]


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
    groq_model: str = "qwen/qwen3.8-27b"
    # Cap each explanation's output tokens so a single request stays under the
    # free tier's 1000 output-tokens-per-minute budget (configurable).
    groq_max_tokens: int = 512

    @field_validator("groq_api_key", mode="before")
    @classmethod
    def _groq_via_grok(cls, value: str | None, info) -> str | None:
        # Allow the older GROK_API_KEY spelling too.
        return value or info.data.get("grok_api_key")

    # --- Environment -------------------------------------------------------
    # ``dev`` (default) allows the insecure fallback secret so local dev works
    # out of the box. Any other value (e.g. ``prod``) demands a real secret.
    environment: str = "dev"

    # --- Security / JWT ----------------------------------------------------
    # Must be overridden with a strong random value (e.g. via ``SECRET_KEY``)
    # outside ``dev`` — a ``model_validator`` below refuses to start otherwise.
    secret_key: str = _INSECURE_DEFAULT_SECRET
    algorithm: str = "HS256"
    access_token_expire_minutes: int = 15
    refresh_token_expire_days: int = 30
    password_min_length: int = 8

    # --- Log file access (POST /logs/analyze) -------------------------------
    # Only files whose resolved path is inside one of these base directories
    # can be tailable remotely. The ``/logs/analyze`` endpoint refuses every
    # other path. Symlinks are handled because the path is resolved first and
    # ``is_relative_to`` is checked against the resolved result.
    allowed_log_dirs: Annotated[list[str], NoDecode] = ["~/.relog/logs"]

    @field_validator("allowed_log_dirs", mode="before")
    @classmethod
    def _decode_allowed_log_dirs(cls, value):
        return _decode_str_list(value)

    @model_validator(mode="after")
    def _security_guards(self) -> "Settings":
        # Refuse to sign JWTs with the well-known default secret outside dev.
        if self.environment.lower() != "dev" and self.secret_key == _INSECURE_DEFAULT_SECRET:
            raise ValueError(
                "SECRET_KEY must be set to a unique secret when ENVIRONMENT != 'dev'. "
                "Generate one with e.g. `python -c 'import secrets; print(secrets.token_urlsafe(48))'`."
            )
        # Credentialed CORS (allow_credentials=True is fixed in main.py) must
        # never pair with a wildcard origin.
        if "*" in self.cors_origins:
            raise ValueError(
                "cors_origins must not contain '*': allow_credentials=True combined "
                "with a wildcard origin lets any website send credentialed requests."
            )
        return self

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
    cors_origins: Annotated[list[str], NoDecode] = ["http://localhost:5173", "http://localhost:3000"]

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _decode_cors_origins(cls, value):
        return _decode_str_list(value)

    # --- OAuth (Google Identity Services, client-side) ---------------------
    google_client_id: str | None = None

    # Shorthand used across the codebase.
    @property
    def groq_key(self) -> str | None:
        return self.groq_api_key or self.grok_api_key


settings = Settings()

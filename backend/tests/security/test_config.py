"""Tests for startup-time configuration guards (JWT secret, CORS)."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.core.config import Settings


def _bare(**kwargs) -> Settings:
    """Construct Settings without loading the real ``backend/.env`` (hermetic)."""
    return Settings(_env_file=None, **kwargs)


def test_default_secret_rejected_outside_dev():
    """The famous default must make production startup fail."""
    with pytest.raises(ValidationError):
        _bare(environment="prod")


def test_explicit_secret_allowed_in_prod():
    settings = _bare(
        environment="prod",
        secret_key="a-long-strong-random-secret",
    )
    assert settings.secret_key == "a-long-strong-random-secret"


def test_dev_allows_insecure_default():
    settings = _bare(environment="dev")
    assert settings.secret_key == "change-me-in-production"


def test_wildcard_cors_origin_rejected_always():
    with pytest.raises(ValidationError):
        _bare(cors_origins=["*"])


def test_explicit_origins_accepted():
    settings = _bare(cors_origins=["https://app.example.com"])
    assert settings.cors_origins == ["https://app.example.com"]
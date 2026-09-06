"""Tests for startup-time configuration guards (JWT secret, CORS)."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.core.config import Settings


def test_default_secret_rejected_outside_dev():
    """The famous default must make production startup fail."""
    with pytest.raises(ValidationError):
        Settings(environment="prod")


def test_explicit_secret_allowed_in_prod():
    settings = Settings(environment="prod", secret_key="a-long-strong-random-secret")
    assert settings.secret_key == "a-long-strong-random-secret"


def test_dev_allows_insecure_default():
    settings = Settings(environment="dev")
    assert settings.secret_key == "change-me-in-production"


def test_wildcard_cors_origin_rejected_always():
    with pytest.raises(ValidationError):
        Settings(cors_origins=["*"])


def test_explicit_origins_accepted():
    settings = Settings(cors_origins=["https://app.example.com"])
    assert settings.cors_origins == ["https://app.example.com"]
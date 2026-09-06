"""Shared fixtures for security regression tests.

The test client runs the real FastAPI app (with lifespan — table creation on
the throwaway DB) with rate limiting disabled so the tests exercise
application logic (lockout, authz) rather than slowapi's per-IP counters.
"""

from __future__ import annotations

import tempfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.rate_limit import limiter
from app.core.security import create_access_token
from app.main import app


@pytest.fixture()
def client():
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture(autouse=True)
def _disable_rate_limiting(monkeypatch):
    """Turn off slowapi so security assertions test our own logic.

    Auth endpoints are limited to 10/minute per IP anyway, which would mask
    per-account lockout behaviour in tests.
    """
    monkeypatch.setattr(limiter, "enabled", False)


@pytest.fixture(autouse=True)
def _reset_login_throttle():
    """Leave no per-email lockout state behind between tests."""
    from app.core.redis_cache import login_throttle

    store = login_throttle._memory
    if store is not None:
        store.clear()
    yield
    if store is not None:
        store.clear()


@pytest.fixture()
def auth_headers():
    return {"Authorization": f"Bearer {create_access_token(subject='user_security_test')}"}


@pytest.fixture()
def allowed_log_dir():
    """A directory that is (temporarily) deemed safe for /logs/analyze."""
    tmp = tempfile.mkdtemp(prefix="relog-allowed-logs-")
    yield Path(tmp)
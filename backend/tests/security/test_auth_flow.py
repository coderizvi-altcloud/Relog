"""Regression tests for the auth flows: registration, login, lockout.

Covers the per-email brute-force lockout, the flattened registration error
(generic message, no email enumeration) and the /auth/config endpoint that
used to 500.
"""

from __future__ import annotations

import uuid

REGISTER_URL = "/api/v1/auth/register"
LOGIN_URL = "/api/v1/auth/login"
CONFIG_URL = "/api/v1/auth/config"

PASSWORD = "correct-horse-battery-staple"


def _email(prefix: str) -> str:
    """Every test gets its own account — the test DB is shared across tests."""
    return f"{prefix}-{uuid.uuid4().hex[:8]}@example.com"


def _register(client, email, password=PASSWORD):
    return client.post(REGISTER_URL, json={"email": email, "password": password})


def _login(client, email, password=PASSWORD):
    return client.post(LOGIN_URL, json={"email": email, "password": password})


def test_register_and_login_roundtrip(client):
    email = _email("roundtrip")
    assert _register(client, email).status_code == 201
    resp = _login(client, email)
    assert resp.status_code == 200
    assert resp.json()["access_token"]


def test_register_returns_generic_message_on_duplicate(client):
    email = _email("dup")
    assert _register(client, email).status_code == 201
    dup = _register(client, email)
    assert dup.status_code == 409
    detail = dup.json()["detail"]
    # Must not reveal that the account exists.
    assert "already" not in detail
    assert "exists" not in detail
    assert email not in detail


def test_wrong_password_rejected(client):
    email = _email("wrongpw")
    _register(client, email)
    assert _login(client, email, password="wrong-password").status_code == 401


def test_public_config_endpoint_returns_200(client):
    """Regression: /auth/config previously referenced a missing ``config`` name."""
    resp = client.get(CONFIG_URL)
    assert resp.status_code == 200
    body = resp.json()
    assert "google_client_id" in body
    assert "groq_configured" in body


def test_account_locked_out_after_repeated_failures(client):
    email = _email("lockout")
    _register(client, email)

    for _ in range(10):
        resp = _login(client, email, password="wrong-password")
        assert resp.status_code == 401

    # 11th attempt — even with the correct password — is locked. 423 (Locked)
    # distinguishes the per-account lockout from slowapi's per-IP 429.
    resp = _login(client, email, password=PASSWORD)
    assert resp.status_code == 423


def test_successful_login_resets_failure_counter(client):
    email = _email("reset")
    _register(client, email)
    for _ in range(5):
        assert _login(client, email, password="wrong-password").status_code == 401

    # A success resets the counter, so the account is not locked after the
    # remaining failures.
    assert _login(client, email, password=PASSWORD).status_code == 200
    for _ in range(9):
        assert _login(client, email, password="wrong-password").status_code == 401
    assert _login(client, email, password=PASSWORD).status_code == 200
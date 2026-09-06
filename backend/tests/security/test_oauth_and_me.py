"""Tests for OAuth login plumbing and the /auth/me profile endpoint.

The frontend (built separately) logs the user in via Google Identity Services,
POSTs the id_token to /auth/google and then wants to know who it is via
/auth/me. These tests keep the provider side hermetic by patching oauth.
"""

from __future__ import annotations

from datetime import datetime, timezone

from app.models.user import User
from app.services import oauth

GOOGLE_URL = "/api/v1/auth/google"
GITHUB_URL = "/api/v1/auth/github"
CONFIG_URL = "/api/v1/auth/config"
ME_URL = "/api/v1/auth/me"


def _fake_user(**overrides) -> User:
    fields = dict(
        id="google_123",
        email="gladys@example.com",
        name="Gladys",
        avatar_url=None,
        provider="google",
        created_at=datetime.now(timezone.utc),
    )
    fields.update(overrides)
    return User(**fields)


def test_google_login_accepts_json_body(client, monkeypatch):
    monkeypatch.setattr(oauth, "authenticate_google", lambda db, token: _fake_user())

    resp = client.post(GOOGLE_URL, json={"access_token": "gidx_token"})

    assert resp.status_code == 200
    body = resp.json()
    assert body["access_token"]
    assert body["refresh_token"]
    assert body["user"]["email"] == "gladys@example.com"
    assert body["user"]["provider"] == "google"


def test_google_login_accepts_query_param(client, monkeypatch):
    monkeypatch.setattr(oauth, "authenticate_google", lambda db, token: _fake_user())

    resp = client.post(f"{GOOGLE_URL}?access_token=gidx_token")

    assert resp.status_code == 200
    assert resp.json()["user"]["name"] == "Gladys"


def test_oauth_login_requires_a_token(client):
    resp = client.post(GOOGLE_URL, json={})
    assert resp.status_code == 422

    resp = client.post(GOOGLE_URL)
    assert resp.status_code == 422


def test_github_login_accepts_json_body(client, monkeypatch):
    monkeypatch.setattr(
        oauth, "authenticate_github", lambda db, token: _fake_user(
            id="github_9", provider="github", name="Ghoul"
        )
    )

    resp = client.post(GITHUB_URL, json={"access_token": "gho_token"})

    assert resp.status_code == 200
    assert resp.json()["user"]["provider"] == "github"


def test_auth_config_exposes_oauth_readiness(client):
    body = client.get(CONFIG_URL).json()
    assert "google_configured" in body
    assert "github_configured" in body
    assert "groq_configured" in body


def test_me_returns_current_user_after_local_register(client):
    email = "me-test@example.com"
    resp = client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "correct-horse-battery-staple"},
    )
    assert resp.status_code == 201
    token = resp.json()["access_token"]

    me = client.get(ME_URL, headers={"Authorization": f"Bearer {token}"})

    assert me.status_code == 200
    assert me.json()["email"] == email

    unauth = client.get(ME_URL)
    assert unauth.status_code == 401
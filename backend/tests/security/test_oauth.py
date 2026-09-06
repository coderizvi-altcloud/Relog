"""Unit tests for OAuth token verification (no network calls).

These exercise the audience/issuer/expiry/scope guards that stop a token
minted for another application from being replayed to sign in.
"""

from __future__ import annotations

import time

import pytest
from fastapi import HTTPException

from app.core import config
from app.services import oauth

GOOGLE_CLIENT_ID = "relog-client-id.apps.googleusercontent.com"

_VALID_GOOGLE = {
    "aud": GOOGLE_CLIENT_ID,
    "iss": "accounts.google.com",
    "sub": "google-user-123",
    "exp": int(time.time()) + 3600,
}


@pytest.mark.parametrize(
    "mutation",
    [
        {"aud": "evil-other-client.apps.googleusercontent.com"},
        {"iss": "https://evil.example"},
        {"exp": int(time.time()) - 60},
        {"exp": "not-a-number"},
        {"sub": None},
    ],
)
def test_google_tokeninfo_rejects_modified_claims(monkeypatch, mutation):
    monkeypatch.setattr(config.settings, "google_client_id", GOOGLE_CLIENT_ID)
    info = {**_VALID_GOOGLE, **mutation}
    with pytest.raises(HTTPException):
        oauth._validate_google_tokeninfo(info)


def test_google_tokeninfo_rejects_when_client_unconfigured(monkeypatch):
    monkeypatch.setattr(config.settings, "google_client_id", None)
    with pytest.raises(HTTPException):
        oauth._validate_google_tokeninfo(_VALID_GOOGLE)


def test_google_tokeninfo_accepts_valid_token(monkeypatch):
    monkeypatch.setattr(config.settings, "google_client_id", GOOGLE_CLIENT_ID)
    oauth._validate_google_tokeninfo(_VALID_GOOGLE)


@pytest.mark.parametrize(
    "header,should_raise",
    [
        (None, False),
        ("", False),
        ("repo, workflow", True),
        ("user, repo", True),
        ("read:user, repo", False),
        ("repo, read:user", False),
    ],
)
def test_github_scope_check(header, should_raise):
    if should_raise:
        with pytest.raises(HTTPException):
            oauth._require_github_scopes(header)
    else:
        oauth._require_github_scopes(header)
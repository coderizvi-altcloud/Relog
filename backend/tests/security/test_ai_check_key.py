"""Tests for the Groq key onboarding endpoint.

The dashboard (and agent) let users paste their own free Groq key from
console.groq.com/keys; this endpoint confirms the key works before it is used
to explain errors. The check is patched here so no network call is made.
"""

from __future__ import annotations

import app.api.v1.endpoints.ai as ai_endpoint

CHECK_URL = "/api/v1/ai/check-key"


def test_check_key_accepts_valid_key(client, monkeypatch):
    monkeypatch.setattr(ai_endpoint, "check_groq_key", lambda key, model=None: None)

    resp = client.post(CHECK_URL, json={"api_key": "gsk_test-valid"})

    assert resp.status_code == 200
    assert resp.json()["valid"] is True
    assert "works" in resp.json()["message"].lower()


def test_check_key_reports_invalid_key(client, monkeypatch):
    monkeypatch.setattr(
        ai_endpoint, "check_groq_key", lambda key, model=None: "Invalid API key: gsk_xxxxx"
    )

    resp = client.post(CHECK_URL, json={"api_key": "gsk_test-invalid"})

    assert resp.status_code == 200
    assert resp.json()["valid"] is False
    assert "invalid" in resp.json()["message"].lower()


def test_check_key_requires_a_key(client):
    resp = client.post(CHECK_URL, json={"api_key": "short"})

    assert resp.status_code == 422


def test_check_key_passes_model_override(client, monkeypatch):
    calls = {}
    monkeypatch.setattr(ai_endpoint, "check_groq_key", lambda key, model=None: calls.update(key=key, model=model) or None)

    resp = client.post(CHECK_URL, json={"api_key": "gsk_1234", "model": "grok-3-mini"})
    assert resp.status_code == 200
    assert calls == {"key": "gsk_1234", "model": "grok-3-mini"}